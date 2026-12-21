import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/connectivity_probe.dart';
import 'package:tt_vpn/subscription_batch.dart';
import 'package:tt_vpn/subscription_import.dart';

import '../loopback_https.dart';
import 'entry.dart' as qa;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test(
    'diagnostics close partial TLS replies and retry on loopback only',
    () async {
      final (server, trust) = await openLocalHttps();
      addTearDown(() => server.close(force: true));
      final requests = StreamIterator(server);
      addTearDown(requests.cancel);
      const limit = Duration(seconds: 5);
      Future<HttpRequest> next() async {
        expect(await requests.moveNext().timeout(limit), true);
        final request = requests.current;
        expect(request.method, 'GET');
        expect(request.uri.toString(), '/?format=json');
        expect(request.headers.host, 'api64.ipify.org');
        expect(request.headers[HttpHeaders.authorizationHeader], isNull);
        expect(request.headers[HttpHeaders.cookieHeader], isNull);
        return request;
      }

      await HttpOverrides.runWithHttpOverrides(() async {
        final first = ConnectivityProbe();
        final failed = expectLater(
          first.attempt(),
          throwsA(isA<IOException>()),
        );
        final peer = await (await next()).response.detachSocket(
          writeHeaders: false,
        );
        try {
          final closed = peer.drain<void>();
          peer.add(
            ascii.encode(
              'HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n'
              '{"ip":"203.0.113.1"}',
            ),
          );
          await peer.flush();
          first.cancel();
          first.cancel();
          await failed.timeout(limit);
          await closed.timeout(limit);
        } finally {
          peer.destroy();
        }
        await expectLater(first.attempt(), throwsStateError);
        final retry = ConnectivityProbe().attempt();
        final response = (await next()).response;
        response.write('{"ip":"203.0.113.2"}');
        await response.close();
        expect((await retry.timeout(limit)).address, '203.0.113.2');
      }, qa.LoopbackOnly(trust, server.port));
    },
  );

  test(
    'QA only connects to authenticated loopback at the approved origin',
    () async {
      final (server, trust) = await openLocalHttps();
      addTearDown(() => server.close(force: true));
      var requests = 0;
      final events = <String>[];
      server.listen((request) async {
        requests++;
        events.add('request');
        request.response.write(
          '{"remarks":"Delta","outbounds":[{"protocol":"hysteria",'
          '"settings":{"address":"delta.invalid","version":2,"port":443},'
          '"streamSettings":{"network":"hysteria","security":"tls",'
          '"hysteriaSettings":{"version":2,"auth":"synthetic"},'
          '"tlsSettings":{"serverName":"delta.invalid","alpn":["h3"]}}}]}',
        );
        await request.response.close();
      });
      final url = Uri.https('127.0.0.1', '/first');
      await HttpOverrides.runWithHttpOverrides(
        () async {
          await expectLater(
            fetchSubscriptionBatch(url),
            throwsA(isA<HandshakeException>()),
          );
        },
        qa.LoopbackOnly(SecurityContext(withTrustedRoots: false), server.port),
      );
      await HttpOverrides.runWithHttpOverrides(
        () async {
          for (final other in [
            Uri.https('other.invalid', '/first'),
            url.replace(query: 'bad'),
          ]) {
            await expectLater(
              fetchSubscriptionBatch(other),
              throwsA(isA<StateError>()),
            );
          }
          final data = await fetchSubscriptionBatch(url);
          expect(data.profiles.single.label, 'Delta');
          expect(data.skipped, 0);
        },
        qa.LoopbackOnly(
          trust,
          server.port,
          beforeFirstSource: () async {
            await Future<void>.delayed(Duration.zero);
            events.add('other writer');
          },
        ),
      );
      expect(requests, 1);
      expect(events, ['other writer', 'request']);
    },
  );

  test('only an acknowledged newer favorite can survive into retry', () async {
    const bridge = MethodChannel('com.ttvpn.platform/widget');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    final seed = File('../compatibility/profiles-0.14.3.json')
        .readAsStringSync();
    final race = qa.RenewalConflict(jsonDecode(seed) as Map);
    String stored = seed;
    var acknowledge = false, commit = false, writes = 0;
    messenger.setMockMethodCallHandler(bridge, (call) async {
      if (call.method == 'qaLoad') return stored;
      if (call.method != 'qaSave') throw StateError('Unexpected reader');
      writes++;
      if (commit) stored = call.arguments as String;
      return acknowledge;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(bridge, null));
    // Neither an attempt still pending nor a failed second write qualifies.
    await expectLater(race.beforeFirstSource(), throwsStateError);
    expect(writes, 0);
    final state = jsonDecode(seed);
    state['subscriptions'][0]['source']['lastAttempt'] = '2026-01-02T00:00:00Z';
    stored = jsonEncode(state);
    await expectLater(race.beforeFirstSource(), throwsStateError);
    acknowledge = true;
    await expectLater(race.beforeFirstSource(), throwsStateError);
    commit = true;
    await race.beforeFirstSource();
    final winner = stored;
    expect(jsonDecode(winner)['library']['items'][1]['favorite'], true);
    await expectLater(race.beforeFirstSource(), throwsStateError);
    for (final mutate in <void Function(dynamic)>[
      (s) => s['library']['items'][1].remove('favorite'),
      (s) => s['subscriptions'][1]['source']['lastAttempt'] =
          '2026-01-02T00:00:00Z',
      (s) => s['subscriptions'][0]['source']['usage']['expire'] = 1,
      (s) => s['library']['items'].add({'label': 'Obsolete'}),
    ]) {
      final damaged = jsonDecode(winner);
      damaged['subscriptions'][0]['source']['lastAttempt'] =
          '2026-01-03T00:00:00Z';
      mutate(damaged);
      stored = jsonEncode(damaged);
      await expectLater(race.beforeFirstSource(), throwsStateError);
    }
    final retry = jsonDecode(winner);
    retry['subscriptions'][0]['source']['lastAttempt'] = '2026-01-03T00:00:00Z';
    stored = jsonEncode(retry);
    await race.beforeFirstSource();
    expect(writes, 3);
  });

  test(
    'live renewals require both confirmed terms and exact group contents',
    () async {
      const bridge = MethodChannel('com.ttvpn.platform/widget');
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      late String stored;
      messenger.setMockMethodCallHandler(bridge, (call) async {
        if (call.method != 'loadProfiles') throw StateError('Unexpected write');
        return stored;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(bridge, null));
      final seed = jsonDecode(
        File('../compatibility/profiles-0.14.3.json').readAsStringSync(),
      );
      final sources = seed['subscriptions'] as List;
      sources.add(jsonDecode(jsonEncode(sources.last)));
      sources[2]['source']['url'] = 'https://127.0.0.1/hidden';
      final state = jsonDecode(jsonEncode(seed));
      final items = state['library']['items'];
      items[1]['favorite'] = true;
      final groups = state['subscriptions'];
      final base = DateTime.utc(2027);
      String date(int days) => base.add(Duration(days: days)).toIso8601String();
      int epoch(int days) =>
          DateTime.parse(date(days)).millisecondsSinceEpoch ~/ 1000;
      final terms = [epoch(30), epoch(90)];
      final renewed = [epoch(119), epoch(180)];
      final fixture = <String, dynamic>{
        'phase': 'due',
        'seed': seed,
        'terms': terms,
        'renewed': <int>[],
      };
      void add(String host, String label) {
        final item = parseSubscriptionBatch(
          'hy2://synthetic@$host.invalid:443#${Uri.encodeComponent(label)}',
        ).profiles.single;
        items.add({'label': item.label, 'config': item.config});
      }

      Future<void> check() async {
        stored = jsonEncode(state);
        await qa.prepareStore(fixture);
      }

      Future<void> reject(void Function(dynamic) mutate) async {
        final dirty = jsonDecode(jsonEncode(state));
        mutate(dirty);
        stored = jsonEncode(dirty);
        await expectLater(qa.prepareStore(fixture), throwsStateError);
      }

      add('delta', 'Delta');
      add('epsilon', 'Epsilon');
      for (final i in [0, 1]) {
        groups[i]['members'] = [3 + i];
        final source = groups[i]['source'];
        source['lastAttempt'] = source['lastSuccess'] = date(0);
        source['usage'] = {
          'upload': 1,
          'download': 2,
          'total': 50,
          'expire': terms[i],
        };
      }
      await check();
      fixture['phase'] = 'pending';
      for (final i in [0, 1]) {
        groups[i]['source']['lastAttempt'] = date(89);
      }
      await check();
      await reject(
        (s) => s['subscriptions'][0]['source']['usage']['expire'] = renewed[0],
      );
      await reject(
        (s) => s['subscriptions'][1]['source']['lastSuccess'] = date(89),
      );
      await reject((s) => s['subscriptions'][1]['members'] = []);
      fixture['phase'] = 'renewed';
      fixture['renewed'] = renewed;
      add('ams', 'Нидерланды');
      add('fra', 'Германия');
      for (final i in [0, 1]) {
        groups[i]['members'] = [5 + i];
        final source = groups[i]['source'];
        source['lastSuccess'] = date(89);
        source['usage'] = {
          'upload': null,
          'download': null,
          'total': null,
          'expire': renewed[i],
        };
      }
      await check();
      await reject((s) => s['subscriptions'][1]['members'] = [5]);
      await reject(
        (s) => s['subscriptions'][2]['source']['lastAttempt'] = date(89),
      );
      await reject(
        (s) => s['library']['items'][3]['config'] = items[4]['config'],
      );
      await reject(
        (s) => s['library']['items'][5]['config'] = items[6]['config'],
      );
      await reject((s) => s['library']['items'][1].remove('favorite'));
      await reject((s) => s['library']['selected'] = 5);
      // Both the host receipt and stored data agree on a wrong term. Reject
      // even this case when it silently drops the customer's remaining day.
      renewed[1] = groups[1]['source']['usage']['expire'] = epoch(179);
      stored = jsonEncode(state);
      await expectLater(qa.prepareStore(fixture), throwsStateError);
      renewed[1] = groups[1]['source']['usage']['expire'] = epoch(180);
      fixture['phase'] = 'returning';
      await check();

      fixture['phase'] = 'web_only';
      for (final i in [0, 1]) {
        groups[i]['source']['lastAttempt'] = date(179);
      }
      final web = groups[0]['source'], mini = groups[1]['source'];
      renewed[0] = web['usage']['expire'] = epoch(209);
      web['lastSuccess'] = date(179);
      await check();
      await reject(
        (s) => s['subscriptions'][0]['source']['lastSuccess'] = date(89),
      );
      await reject(
        (s) => s['subscriptions'][1]['source']['lastAttempt'] = date(89),
      );
      await reject(
        (s) => s['subscriptions'][1]['source']['lastSuccess'] = date(179),
      );
      await reject(
        (s) => s['subscriptions'][1]['source']['usage']['expire'] = epoch(270),
      );
      await reject((s) => s['library']['items'].add(items[6]));

      fixture['phase'] = 'both_again';
      renewed[1] = mini['usage']['expire'] = epoch(270);
      mini['lastSuccess'] = date(179);
      await check();
      await reject(
        (s) => s['subscriptions'][1]['source']['lastSuccess'] = date(89),
      );
      fixture['phase'] = 'imported';
      add('zeta', 'Zeta');
      groups.add({
        'members': [7],
        'source': {
          'url': 'https://127.0.0.1/new',
          'autoRefresh': false,
          'refreshHours': 24,
          'title': '',
          'lastAttempt': date(179),
          'lastSuccess': date(179),
          'usage': {'upload': 1, 'download': 2, 'total': 50, 'expire': epoch(270)},
        },
      });
      await check();
      await reject((s) => s['subscriptions'][3]['source']['autoRefresh'] = true);
      await reject((s) => s['subscriptions'][3]['members'] = [6, 7]);
      await reject((s) => s['library']['items'][7]['config'] = items[6]['config']);
      await reject((s) => s['subscriptions'].removeAt(3));
      await reject((s) => s['subscriptions'][1]['members'] = [7]);
      renewed[1] = mini['usage']['expire'] = epoch(269);
      stored = jsonEncode(state);
      await expectLater(qa.prepareStore(fixture), throwsStateError);
    },
  );

  test(
    'cold checks never re-seed, hide damage or accept an incomplete membership',
    () async {
      const bridge = MethodChannel('com.ttvpn.platform/widget');
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      String? stored;
      var writes = 0;
      messenger.setMockMethodCallHandler(bridge, (call) async {
        if (call.method == 'loadProfiles') return stored;
        if (call.method == 'saveProfiles') {
          writes++;
          stored = call.arguments as String;
          return true;
        }
        throw StateError('Unexpected bridge call');
      });
      addTearDown(() => messenger.setMockMethodCallHandler(bridge, null));
      final seed = jsonDecode(
        File('../compatibility/profiles-0.14.3.json').readAsStringSync(),
      );
      final groups = seed['subscriptions'] as List;
      groups.add(jsonDecode(jsonEncode(groups.last)));
      final test = {
        'phase': 'empty',
        'seed': seed,
        'terms': [1, 2],
      };
      await qa.prepareStore(test);
      await expectLater(qa.prepareStore(test), throwsStateError);
      final state = jsonDecode(stored!);
      final sources = state['subscriptions'];
      final items = state['library']['items'];
      test['phase'] = 'background';
      await expectLater(qa.prepareStore(test), throwsStateError);
      sources[1]['source']['lastAttempt'] = '2026-01-02T00:00:00.000Z';
      stored = jsonEncode(state);
      await qa.prepareStore(test);
      items[1]['favorite'] = true;

      for (final i in [0, 1]) {
        test['phase'] = i == 0 ? 'stopped' : 'complete';
        final source = sources[i]['source'];
        source['lastAttempt'] = source['lastSuccess'] =
            '2026-01-03T00:00:00.000Z';
        source['usage']['expire'] = i + 1;
        items.add({'label': i == 0 ? 'Delta' : 'Epsilon'});
        stored = jsonEncode(state);
        await expectLater(qa.prepareStore(test), throwsStateError);
        sources[i]['members'] = [3 + i];
        stored = jsonEncode(state);
        await qa.prepareStore(test);
        if (i == 0) {
          test['phase'] = 'offline';
          await qa.prepareStore(test);
          final wrongTerm = jsonDecode(stored!);
          wrongTerm['subscriptions'][1]['source']['usage']['expire'] = 2;
          stored = jsonEncode(wrongTerm);
          await expectLater(qa.prepareStore(test), throwsStateError);
        }
      }
      for (final mutate in <void Function(dynamic)>[
        (s) => s['library']['selected'] = 0,
        (s) => s['library']['items'][0]['favorite'] = false,
        (s) => s['library']['items'][1].remove('favorite'),
        (s) => s['subscriptions'][2]['members'] = [],
        (s) => s['subscriptions'][0]['source']['usage']['expire'] = 2,
      ]) {
        final dirty = jsonDecode(jsonEncode(state));
        mutate(dirty);
        stored = jsonEncode(dirty);
        await expectLater(qa.prepareStore(test), throwsStateError);
      }
      expect(writes, 1);
    },
  );
}
