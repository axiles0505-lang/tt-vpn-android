// Flutter + real TLS on loopback. Storage, config checking and the native VPN
// are simulated. No secrets, HTTP exceptions or payloads are sent to the log.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/main.dart';

import 'loopback_https.dart';

final _now = DateTime.utc(2027, 1, 1);
const _renewed = 1893456000; // 2030-01-01 UTC
const _paths = ['/first', '/second', '/second'];

class _Provider extends HttpOverrides {
  _Provider(this.server, this.trust);
  final HttpServer server;
  final SecurityContext trust;
  final paths = <String>[];
  int connections = 0;
  bool stalled = false, disconnected = false, unexpected = false;

  @override
  HttpClient createHttpClient(SecurityContext? context) {
    final client = super.createHttpClient(trust);
    client.findProxy = (_) => 'DIRECT';
    client.connectionFactory = (uri, proxy, port) {
      if (connections >= _paths.length ||
          proxy != null ||
          port != null ||
          uri != Uri.https('127.0.0.1', _paths[connections])) {
        unexpected = true;
        throw StateError('Unexpected destination');
      }
      connections++;
      return SecureSocket.startConnect(
        InternetAddress.loopbackIPv4,
        server.port,
        context: trust,
      );
    };
    return client;
  }

  Future<void> respond(HttpRequest request) async {
    if (request.method != 'GET' ||
        paths.length >= _paths.length ||
        request.uri.toString() != _paths[paths.length] ||
        request.headers[HttpHeaders.authorizationHeader] != null ||
        request.headers[HttpHeaders.cookieHeader] != null) {
      unexpected = true;
      request.response.statusCode = 400;
      await request.response.close();
      return;
    }
    paths.add(request.uri.path);
    final response = request.response;
    if (paths.length == 2) {
      // A perfectly parseable server arrived, but the list never finished.
      final peer = await response.detachSocket(writeHeaders: false);
      try {
        final closed = peer.drain<void>();
        peer.add(
          ascii.encode(
            'HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n'
            'hy2://synthetic@partial.invalid:443#Partial\n',
          ),
        );
        await peer.flush();
        stalled = true;
        await closed.timeout(const Duration(seconds: 10));
        disconnected = true;
      } finally {
        peer.destroy();
      }
      return;
    }
    final name = paths.length == 1 ? 'Delta' : 'Epsilon';
    response.headers.set(
      'Subscription-Userinfo',
      'upload=1; download=2; total=50; expire=$_renewed',
    );
    response.write('hy2://synthetic@$name.invalid:443#$name');
    await response.close();
  }
}

Future<void> _until(
  WidgetTester tester,
  bool Function() condition,
  String stage,
) async {
  // Keep the test clock well inside the client's 25 s timeout. Give the OS
  // socket event loop time to deliver real encrypted data between frames.
  for (var i = 0; i < 250; i++) {
    await tester.pump(const Duration(milliseconds: 20));
    if (condition()) return;
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 20)),
    );
  }
  fail('TLS fixture did not reach $stage');
}

void main() {
  for (final auto in [false, true]) {
    testWidgets(
      '0.14.3 over real loopback TLS: ${auto ? "auto + background" : "filtered + Stop"} then retry',
      (tester) async {
        final provider = (await tester.runAsync(() async {
          final (server, trust) = await openLocalHttps();
          final result = _Provider(server, trust);
          server.listen(result.respond);
          return result;
        }))!;
        addTearDown(() async {
          await provider.server.close(force: true);
        });
        final original = jsonDecode(
          File('../compatibility/profiles-0.14.3.json').readAsStringSync(),
        );
        final groups = original['subscriptions'] as List;
        groups.add(jsonDecode(jsonEncode(groups.last)));
        for (final (i, path) in ['/first', '/second', '/hidden'].indexed) {
          final source = groups[i]['source'];
          source['url'] = Uri.https('127.0.0.1', path).toString();
          source['title'] = 'Group $i';
          source['autoRefresh'] = auto && i != 2;
          source['lastAttempt'] = null;
          source['usage']['expire'] = i == 2 ? _renewed : 1;
        }
        var stored = jsonEncode(original);
        var starts = 0;
        var writes = 0;
        const native = MethodChannel('dev.idy.sing_box_flutter/methods');
        const events = MethodChannel('dev.idy.sing_box_flutter/events');
        const bridge = MethodChannel('com.ttvpn.platform/widget');
        final messenger = tester.binding.defaultBinaryMessenger;
        messenger.setMockMethodCallHandler(events, (_) async => null);
        messenger.setMockMethodCallHandler(native, (call) async {
          if (call.method == 'getVersion') return 'synthetic';
          if (call.method == 'getStatus') return {'state': 'disconnected'};
          if (call.method == 'start' || call.method == 'requestPermission')
            starts++;
          return null;
        });
        messenger.setMockMethodCallHandler(bridge, (call) async {
          if (call.method == 'loadProfiles') return stored;
          if (call.method == 'saveProfiles') {
            writes++;
            stored = call.arguments as String;
          }
          if (call.method == 'listApps') return <Object>[];
          if (call.method == 'vpnProtectionStatus') return <String, bool?>{};
          if (call.method == 'readTraffic') return null;
          return true;
        });
        addTearDown(() {
          for (final channel in [native, events, bridge]) {
            messenger.setMockMethodCallHandler(channel, null);
          }
        });
        tester.view.physicalSize = const Size(400, 960);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        tester.binding.handleAppLifecycleStateChanged(
          AppLifecycleState.resumed,
        );

        await HttpOverrides.runWithHttpOverrides(() async {
          Future<void> selectFilter(int count) async {
            await tester.tap(find.byIcon(Icons.layers_outlined).last);
            await tester.pumpAndSettle();
            await tester.tap(find.text('Проверить срок · $count'));
            await tester.pumpAndSettle();
            expect(find.text('Group 2'), findsNothing);
            await tester.tap(find.text('Обновить показанные'));
          }

          await tester.pumpWidget(TTApp(now: () => _now));
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 350));
          if (!auto) {
            await tester.pumpAndSettle();
            await selectFilter(2);
          }
          await _until(
            tester,
            () => provider.stalled,
            'incomplete second response',
          );
          expect(writes, 3);
          if (auto) {
            tester.binding.handleAppLifecycleStateChanged(
              AppLifecycleState.inactive,
            );
          } else {
            await tester.tap(find.text('Стоп'));
          }
          await _until(
            tester,
            () => provider.disconnected,
            'client disconnect',
          );
          if (auto) {
            tester.binding.handleAppLifecycleStateChanged(
              AppLifecycleState.resumed,
            );
          }
          await tester.pumpAndSettle();
          final saved = jsonDecode(stored);
          final after = saved['subscriptions'];
          expect(after[0]['members'], [3]);
          expect(after[0]['source']['usage']['expire'], _renewed);
          expect(after[1]['members'], groups[1]['members']);
          expect(after[1]['source']['usage'], groups[1]['source']['usage']);
          expect(
            after[1]['source']['lastSuccess'],
            groups[1]['source']['lastSuccess'],
          );
          expect(after[2], groups[2]);
          expect(saved['library']['items'], hasLength(4));

          // Recreate the widget from the persisted snapshot. Only the unfinished
          // group still needs attention, with no unsolicited retry at startup.
          await tester.pumpWidget(const SizedBox.shrink());
          await tester.pumpWidget(TTApp(now: () => _now));
          await tester.pumpAndSettle();
          expect(provider.connections, 2);
          await selectFilter(1);
          await _until(tester, () => writes == 5, 'retry commit');
          await tester.pumpAndSettle();
          final result = jsonDecode(stored);
          final library = result['library'];
          expect(library['selected'], original['library']['selected']);
          expect(
            library['items'].take(3).toList(),
            original['library']['items'],
          );
          expect(library['items'].skip(3).map((p) => p['label']).toList(), [
            'Delta',
            'Epsilon',
          ]);
          expect(result['subscriptions'][0], after[0]);
          expect(result['subscriptions'][1]['members'], [4]);
          expect(
            result['subscriptions'][1]['source']['usage']['expire'],
            _renewed,
          );
          expect(result['subscriptions'][2], groups[2]);
          expect(find.byType(FilterChip), findsNothing);
          expect(find.text('Обновить все'), findsOneWidget);
          expect(provider.paths, _paths);
          expect(provider.connections, 3);
          expect(provider.unexpected, isFalse);
          expect(starts, 0);
          await tester.pumpWidget(const SizedBox.shrink());
        }, provider);
      },
    );
  }
}
