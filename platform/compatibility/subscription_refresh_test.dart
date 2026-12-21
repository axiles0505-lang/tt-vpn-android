// Exercise the first refresh after upgrading an existing library. HttpClient
// is replaced before building TTApp and no socket or native VPN is opened.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/main.dart';
import 'package:tt_vpn/subscription.dart';
import 'package:tt_vpn/subscription_batch.dart';
import 'package:tt_vpn/subscription_import.dart';
import 'package:tt_vpn/subscription_usage.dart';

class _Headers extends Fake implements HttpHeaders {
  _Headers({this.expired = false, this.metadata = const {}});
  final Map<String, List<String>> metadata;
  final bool expired;
  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {}

  @override
  List<String>? operator [](String name) => name == 'subscription-userinfo'
      ? [expired ? 'upload=49; download=2; total=50; expire=1'
                 : 'upload=1; download=2; total=50']
      : metadata[name];
}

class _Reply extends Stream<List<int>> implements HttpClientResponse {
  _Reply(this.statusCode, this.body,
      {this.stream, bool expired = false, Map<String, List<String>> metadata = const {}})
      : headers = _Headers(expired: expired, metadata: metadata);
  @override
  final int statusCode;
  final String body;
  final Stream<List<int>>? stream;
  @override
  final _Headers headers;
  @override
  HttpClientResponseCompressionState get compressionState =>
      headers['content-encoding']?.single == 'gzip'
          ? HttpClientResponseCompressionState.decompressed
          : HttpClientResponseCompressionState.notCompressed;
  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int>)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) => (stream ?? Stream.value(utf8.encode(body))).listen(
    onData,
    onError: onError,
    onDone: onDone,
    cancelOnError: cancelOnError,
  );
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Request extends Fake implements HttpClientRequest {
  _Request(this.reply);
  final Future<HttpClientResponse> reply;
  @override
  final headers = _Headers();
  @override
  bool followRedirects = true;
  @override
  Future<HttpClientResponse> close() {
    sent = true;
    return reply;
  }
  bool sent = false;
}

class _Client extends Fake implements HttpClient {
  final requested = <Uri>[];
  final reply = Completer<HttpClientResponse>();
  late _Request request;
  Completer<void>? resolving;
  @override
  Duration? connectionTimeout;
  @override
  Future<HttpClientRequest> getUrl(Uri url) async {
    requested.add(url);
    if (url.host != 'unit.invalid' || requested.length != 1) {
      throw StateError('Unexpected HTTP request');
    }
    if (resolving != null) await resolving!.future;
    return request = _Request(reply.future);
  }

  @override
  void close({bool force = false}) {
    if (force) forcedCloses++;
  }

  int forcedCloses = 0;
}

enum _Refresh {
  complete,
  partial,
  truncatedAtRecord,
  rangedResponse,
  decompressed,
  manualStopRetry,
  manualResume,
  disposeDuringRefresh,
  stopDuringSecond,
  mixedResults,
  pendingWrite,
  coreRejectsOne,
  coreTimeout,
  expiredAndExhausted,
  refreshFiltered,
  backgroundRoundTrip,
  attemptRefused,
  unavailable,
  invalid,
  timeout,
  stopBatch,
  vpnStarted,
  staleNativeStatus,
  storageRefused,
  storageError,
  cancelAtCommit,
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const native = MethodChannel('dev.idy.sing_box_flutter/methods');
  const events = MethodChannel('dev.idy.sing_box_flutter/events');
  const bridge = MethodChannel('com.ttvpn.platform/widget');
  const link = 'hy2://synthetic@delta.invalid:443#Delta';
  const second = 'hy2://synthetic@epsilon.invalid:443#Epsilon';
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final fixture = File('../compatibility/profiles-0.14.3.json')
      .readAsStringSync();

  test('Mini App purchase, independent renewal and synthetic Android feed', () {
    final result = Process.runSync(
      'python3',
      ['-B', '../billing/store_contract.py'],
    );
    expect(result.exitCode, 0, reason: result.stderr.toString());
    final sample = jsonDecode(result.stdout as String);
    final states = (sample['states'] as List)
        .cast<String>()
        .map(SubscriptionSnapshot.parse)
        .toList();
    expect(states.map((value) => value.state), [
      SubscriptionState.none,
      SubscriptionState.pendingActivation,
      SubscriptionState.active,
      SubscriptionState.pendingActivation,
      SubscriptionState.active,
      SubscriptionState.expired,
    ]);
    expect(states[4].expiresAt, states.first.serverTime.add(const Duration(days: 120)));
    final batch = parseSubscriptionBatch(sample['feed']['body'] as String);
    expect(batch.skipped, 0);
    expect(batch.profiles.map((profile) => profile.label), [
      'Нидерланды',
      'Германия',
    ]);
    final usage = SubscriptionUsage.parseHeader(sample['feed']['usage'] as String);
    expect(usage?.expiry, states[4].expiresAt);
  });

  final endpoint = Uri.parse('https://unit.invalid/sub/0');
  test('classify HTTP failures before reading or exposing the response', () async {
    for (final (status, issue) in [
      (401, SubscriptionIssue.access), (403, SubscriptionIssue.access),
      (404, SubscriptionIssue.missing), (410, SubscriptionIssue.missing),
      (429, SubscriptionIssue.rateLimited),
      (500, SubscriptionIssue.unavailable), (503, SubscriptionIssue.unavailable),
    ]) {
      final client = _Client();
      var read = false;
      final body = StreamController<List<int>>(onListen: () => read = true);
      client.reply.complete(_Reply(status, '', stream: body.stream));
      await HttpOverrides.runZoned(() async {
        await expectLater(fetchSubscriptionBatch(endpoint),
          throwsA(isA<SubscriptionHttpException>()
              .having((e) => e.issue, 'category', issue)
              .having((e) => e.uri, 'private URI', isNull)
              .having((e) => e.message, 'message', 'Subscription request rejected')));
      }, createHttpClient: (_) => client);
      expect(read, isFalse);
      expect(client.forcedCloses, 1);
      unawaited(body.close());
    }
  });

  testWidgets('retry only visible incomplete sources across a restart and an access denial',
      (tester) async {
    final original = jsonDecode(fixture);
    final groups = original['subscriptions'] as List;
    final hidden = jsonDecode(jsonEncode(groups.last));
    hidden['source']['url'] = 'https://unit.invalid/sub/2';
    hidden['source']['title'] = 'Hidden';
    hidden['source']['lastSuccess'] = null;
    for (final group in groups) {
      group['source']['usage']['expire'] = 1;
    }
    groups.first['source']['lastAttempt'] = '2025-01-02T00:00:00.000Z';
    groups.add(hidden);
    var stored = jsonEncode(original);
    var starts = 0, checks = 0, requests = 0;
    final clients = List.generate(8, (_) => _Client());
    messenger.setMockMethodCallHandler(events, (_) async => null);
    messenger.setMockMethodCallHandler(native, (call) async {
      if (call.method == 'getVersion') return 'synthetic';
      if (call.method == 'getStatus') return {'state': 'disconnected'};
      if (call.method == 'start' || call.method == 'requestPermission') starts++;
      if (call.method == 'checkConfig') checks++;
      return null;
    });
    messenger.setMockMethodCallHandler(bridge, (call) async {
      if (call.method == 'loadProfiles') return stored;
      if (call.method == 'saveProfiles') stored = call.arguments as String;
      if (call.method == 'listApps') return <Object>[];
      if (call.method == 'vpnProtectionStatus') return <String, bool?>{};
      if (call.method == 'readTraffic') return null;
      return true;
    });
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    tester.view.physicalSize = const Size(360, 1100);
    tester.view.devicePixelRatio = 1;
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
      for (final channel in [native, events, bridge]) {
        messenger.setMockMethodCallHandler(channel, null);
      }
    });
    Future<void> tap(Finder target) async {
      await tester.ensureVisible(target);
      await tester.tap(target);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pump(const Duration(milliseconds: 400));
    }
    const hint = 'Доступ к списку закрыт';
    const retry = 'Повторить незавершённые · ';
    await HttpOverrides.runZoned(() async {
      for (var pass = 0; pass < 2; pass++) {
        await tester.pumpWidget(const TTApp());
        await tester.pumpAndSettle();
        await tap(find.byIcon(Icons.layers_outlined).last);
        expect(find.textContaining(hint), findsNothing);
        expect(find.text('${retry}2'), findsOneWidget);
        await tap(find.text('Проверить срок · 2'));
        expect(find.text('Hidden'), findsNothing);
        clients[pass].reply.complete(_Reply(pass == 0 ? 403 : 200, link));
        await tap(find.text('${retry}1'));
        expect(requests, pass + 1);
        expect(clients[pass].requested, [endpoint]);
        final snapshot = jsonDecode(stored);
        final saved = snapshot['subscriptions'] as List;
        expect(saved[1], groups[1]);
        expect(saved[2], hidden);
        expect(snapshot['library']['selected'], original['library']['selected']);
        if (pass == 0) {
          expect(checks, 0);
          expect(find.textContaining(hint), findsOneWidget);
          expect(find.textContaining('Delta'), findsNothing);
          expect(find.text('${retry}1'), findsOneWidget);
          expect(snapshot['library'], original['library']);
          expect(saved.first['source']['lastAttempt'], isNot(groups.first['source']['lastAttempt']));
          saved.first['source']['lastAttempt'] = groups.first['source']['lastAttempt'];
          expect(saved.first, groups.first);
          await tester.pumpWidget(const SizedBox.shrink());
        } else {
          expect(checks, 1);
          expect(saved.first['members'], [3]);
          expect(find.textContaining(hint), findsNothing);
          expect(find.textContaining(retry), findsNothing);
          await tap(find.byType(FilterChip));
          expect(find.text('${retry}1'), findsOneWidget);
        }
      }
      // Two different failures in the same batch must stay with their own
      // groups. A successful third provider must not be queried on retry.
      clients[2].reply.complete(_Reply(410, link));
      clients[3].reply.complete(_Reply(503, link));
      clients[4].reply.complete(_Reply(200, second));
      await tap(find.text('Обновить все'));
      expect(requests, 5);
      expect(find.textContaining('Полностью обновлено 1 из 3'), findsOneWidget);
      expect(find.descendant(of: find.widgetWithText(ExpansionTile, 'Source 0'),
        matching: find.textContaining('Список не найден')), findsOneWidget);
      expect(find.descendant(of: find.widgetWithText(ExpansionTile, 'Source 1'),
        matching: find.textContaining('Поставщик временно недоступен')), findsOneWidget);
      final third = jsonDecode(stored)['subscriptions'][2];
      clients[5].reply.complete(_Reply(200, link));
      clients[6].reply.complete(_Reply(200, second));
      await tap(find.text('${retry}2'));
      expect(requests, 7);
      expect(clients[5].requested, [endpoint]);
      expect(clients[6].requested, [Uri.parse('https://unit.invalid/sub/1')]);
      expect(jsonDecode(stored)['subscriptions'][2], third);
      expect(find.textContaining(retry), findsNothing);
      expect(find.textContaining('Список не найден'), findsNothing);
      expect(find.textContaining('Поставщик временно недоступен'), findsNothing);
      final beforeImport = stored;
      await tap(find.text('Добавить').first);
      await tester.enterText(find.byType(TextField), 'https://unit.invalid/new');
      await tap(find.text('Далее'));
      clients.last.reply.complete(_Reply(429, 'untrusted-response'));
      await tap(find.text('Импортировать'));
      await tester.pumpAndSettle();
      expect(requests, 8);
      expect(find.textContaining('Слишком много запросов'), findsWidgets);
      expect(find.textContaining('untrusted-response'), findsNothing);
      expect(stored, beforeImport);
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    }, createHttpClient: (_) => clients[requests++]);
  });

  testWidgets('first download requires current consent and can stop or resume without losing old servers',
      (tester) async {
    const url = 'https://unit.invalid/new';
    final old = jsonDecode(fixture);
    for (final group in old['subscriptions']) {
      group['source']['autoRefresh'] = false;
    }
    final before = jsonEncode(old);
    var stored = before;
    var writes = 0, checks = 0, starts = 0;
    final clients = <_Client>[];
    messenger.setMockMethodCallHandler(events, (_) async => null);
    messenger.setMockMethodCallHandler(native, (call) async {
      if (call.method == 'getVersion') return 'synthetic';
      if (call.method == 'getStatus') return {'state': 'disconnected'};
      if (call.method == 'start' || call.method == 'requestPermission') starts++;
      if (call.method == 'checkConfig') checks++;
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
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
      for (final channel in [native, events, bridge]) {
        messenger.setMockMethodCallHandler(channel, null);
      }
    });
    Future<void> tap(Finder item) async {
      await tester.ensureVisible(item);
      await tester.tap(item);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 450));
      await tester.pump(const Duration(milliseconds: 450));
    }
    Future<void> enter([String address = url]) async {
      await tap(find.text('Добавить').first);
      await tester.enterText(find.byType(TextField), address);
      await tap(find.text('Далее'));
    }
    Future<void> resume() async {
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      await tester.pump();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();
    }
    await HttpOverrides.runZoned(() async {
      await tester.pumpWidget(const TTApp());
      await tester.pumpAndSettle();
      await tap(find.byIcon(Icons.layers_outlined).last);
      await enter('$url/${'x' * 4096}');
      expect(find.textContaining('Запрос не отправлен'), findsWidgets);
      expect(find.text('Импортировать'), findsNothing);
      await enter();
      await resume();
      await tap(find.text('Импортировать'));
      expect(clients, isEmpty);
      for (final stop in [true, false]) {
        await enter();
        await tap(find.text('Импортировать'));
        final client = clients.last;
        expect(client.request.sent, isTrue);
        expect(find.text('Стоп'), findsOneWidget);
        if (stop) {
          await tap(find.text('Стоп'));
        } else {
          await resume();
        }
        client.reply.complete(_Reply(200, link));
        await tester.pumpAndSettle();
        expect(client.forcedCloses, 1);
        expect(find.text('Стоп'), findsNothing);
        expect(find.text('Импорт серверов'), findsNothing);
        expect(stored, before);
      }
      expect(writes, 0);
      expect(checks, 0);
      for (final stale in [true, false]) {
        await enter();
        await tap(find.text('Импортировать'));
        clients.last.reply.complete(_Reply(200, link));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 450));
        if (stale) {
          expect(writes, 0);
          await tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Добавить')));
        }
        expect(find.text('Сохранить источник подписки?'), findsOneWidget);
        if (stale) await resume();
        await tap(find.text('Сохранить'));
        final saved = jsonDecode(stored);
        expect(writes, stale ? 1 : 2);
        expect(saved['library']['items'], hasLength(4));
        expect(saved['library']['selected'], old['library']['selected']);
        expect(saved['subscriptions'], hasLength(stale ? 2 : 3));
        expect(saved['subscriptions'].take(2).toList(), old['subscriptions']);
        if (!stale) {
          expect(saved['subscriptions'].last['source']['autoRefresh'], isFalse);
          expect(saved['subscriptions'].last['members'], [3]);
        }
      }
      expect(clients, hasLength(4));
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    }, createHttpClient: (_) {
      clients.add(_Client());
      return clients.last;
    });
  });

  test('stop during connection setup never sends a late request', () async {
    final client = _Client()..resolving = Completer<void>();
    final stop = Completer<void>();
    await HttpOverrides.runZoned(() async {
      final result = fetchSubscriptionBatch(endpoint, cancelled: stop.future);
      expect(client.requested, [endpoint]);
      stop.complete();
      await expectLater(result, throwsA(isA<HttpException>()));
      expect(client.forcedCloses, 1);
      client.resolving!.complete();
      await Future<void>.delayed(Duration.zero);
      expect(client.request.sent, isFalse);
    }, createHttpClient: (_) => client);
  });

  test('cancelling a stalled body ignores late transport errors', () async {
    final client = _Client();
    final stop = Completer<void>();
    final listening = Completer<void>();
    final body = StreamController<List<int>>(onListen: listening.complete);
    client.reply.complete(_Reply(200, '', stream: body.stream));
    await HttpOverrides.runZoned(() async {
      final result = fetchSubscriptionBatch(endpoint, cancelled: stop.future);
      await listening.future;
      body.add(utf8.encode(link));
      stop.complete();
      await expectLater(result, throwsA(isA<HttpException>()));
      expect(client.forcedCloses, 1);
      body.addError(const HttpException('synthetic disconnect'));
      await body.close();
    }, createHttpClient: (_) => client);
  });

  test('length is measured in bytes and ambiguous metadata cannot retire servers', () async {
    const body = 'hy2://synthetic@delta.invalid:443#Пример';
    final size = utf8.encode(body).length;
    for (final lengths in [
      ['$size'], ['$size', '$size'], ['${body.length}'], ['-1'], ['bad'], ['0']
    ]) {
      final client = _Client();
      client.reply.complete(_Reply(200, body, metadata: {'content-length': lengths}));
      await HttpOverrides.runZoned(() async {
        final response = fetchSubscriptionBatch(endpoint);
        if (lengths.length == 1 && lengths.single == '$size') {
          expect((await response).profiles.single.label, 'Пример');
        } else {
          await expectLater(response, throwsA(isA<HttpException>()));
        }
        expect(client.forcedCloses, 1);
      }, createHttpClient: (_) => client);
    }
  });

  for (final scenario in _Refresh.values) {
    testWidgets(
      'subscription refresh after 0.14.3: ${scenario.name}',
      (tester) async {
        final client = _Client();
        final nextClient = _Client();
        var clients = 0;
        final filtered = scenario == _Refresh.refreshFiltered;
        final manualFirst = filtered || scenario == _Refresh.manualStopRetry ||
            scenario == _Refresh.manualResume;
        final original = jsonDecode(fixture);
        final groups = original['subscriptions'] as List;
        final manualAfterDisconnect = scenario == _Refresh.manualResume;
        final multiple = scenario == _Refresh.stopDuringSecond ||
            scenario == _Refresh.mixedResults;
        groups.first['source']['autoRefresh'] = !manualFirst || manualAfterDisconnect;
        groups.first['source']['lastAttempt'] = null;
        if (filtered) {
          groups.first['source']['usage']['expire'] = 1;
          groups.last['source']['usage']['expire'] = 0;
        }
        if (scenario == _Refresh.stopBatch || multiple) {
          groups.last['source']['autoRefresh'] = true;
          groups.last['source']['lastAttempt'] = null;
        }
        var stored = jsonEncode(original);
        var attemptedWrites = 0;
        var checked = 0;
        final delayedCheck = Completer<void>();
        var starts = 0;
        var state = manualAfterDisconnect ? 'connected' : 'disconnected';
        final delayedWrite = Completer<void>();
        Completer<Map<String, String>>? pendingStatus;
        Completer<Map<String, String>>? staleRead;
        Completer<void>? profileCleared;
        messenger.setMockMethodCallHandler(events, (_) async => null);
        messenger.setMockMethodCallHandler(native, (call) async {
          if (call.method == 'getVersion') return 'synthetic';
          if (call.method == 'checkConfig' && ++checked == 2) {
            if (scenario == _Refresh.coreTimeout) await delayedCheck.future;
            if (scenario == _Refresh.coreRejectsOne) {
              throw PlatformException(code: 'invalid');
            }
          }
          if (call.method == 'getStatus') {
            final pending = pendingStatus;
            if (pending != null) {
              pendingStatus = null;
              return pending.future;
            }
            return {'state': state};
          }
          if (call.method == 'start' || call.method == 'requestPermission')
            starts++;
          return null;
        });
        messenger.setMockMethodCallHandler(bridge, (call) async {
          if (call.method == 'loadProfiles') return stored;
          if (call.method == 'saveProfiles') {
            attemptedWrites++;
            if (attemptedWrites == 1 && scenario == _Refresh.attemptRefused) {
              return false;
            }
            if (attemptedWrites == 2) {
              if (scenario == _Refresh.pendingWrite) await delayedWrite.future;
              if (scenario == _Refresh.storageRefused) return false;
              if (scenario == _Refresh.storageError) {
                throw PlatformException(code: 'profile_storage');
              }
            }
            stored = call.arguments as String;
          }
          if (call.method == 'listApps') {
            return [
              {'package': 'example.app.synthetic', 'label': 'Demo'},
            ];
          }
          if (call.method == 'vpnProtectionStatus') return <String, bool?>{};
          if (call.method == 'readTraffic') return null;
          if (call.method == 'selectProfile' && call.arguments == null) {
            profileCleared?.complete();
          }
          return true;
        });
        addTearDown(() {
          for (final channel in [native, events, bridge]) {
            messenger.setMockMethodCallHandler(channel, null);
          }
        });
        tester.binding.handleAppLifecycleStateChanged(
          AppLifecycleState.resumed,
        );
        tester.view.physicalSize = const Size(400, 840);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        await HttpOverrides.runZoned(() async {
          await tester.pumpWidget(const TTApp());
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 350));
          if (filtered) {
            await tester.pumpAndSettle();
            await tester.tap(find.byIcon(Icons.layers_outlined).last);
            await tester.pumpAndSettle();
            await tester.tap(find.text('Проверить срок · 1'));
            await tester.pumpAndSettle();
            expect(find.text('Source 1'), findsNothing);
            expect(clients, 0);
            await tester.tap(find.text('Обновить показанные'));
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 350));
            expect(client.requested, [Uri.parse('https://unit.invalid/sub/0')]);
            expect(find.text('Обновление 1 из 1'), findsOneWidget);
            client.reply.complete(_Reply(200, link));
            await tester.pumpAndSettle();
            expect(clients, 1);
            expect(attemptedWrites, 2);
            expect(find.text('Срок подписки истёк'), findsNothing);
            expect(find.byType(FilterChip), findsNothing);
            expect(find.text('Обновить все'), findsOneWidget);
            expect(find.text('Source 1'), findsOneWidget);
            final result = jsonDecode(stored);
            expect(result['subscriptions'].first['members'], [3]);
            expect(result['subscriptions'].last, groups.last);
            expect(result['library']['items'].take(3).toList(), original['library']['items']);
            expect(result['library']['selected'], original['library']['selected']);
            expect(starts, 0);
            await tester.pumpWidget(const SizedBox.shrink());
            return;
          }
          if (scenario == _Refresh.attemptRefused) {
            await tester.pumpAndSettle();
            expect(client.requested, isEmpty);
            expect(attemptedWrites, 1);
            expect(stored == jsonEncode(original), isTrue);
            await tester.tap(find.byIcon(Icons.tune).last);
            await tester.pumpAndSettle();
            final compact = find.text('Компактный главный экран');
            await tester.scrollUntilVisible(compact, 340,
                scrollable: find.byType(Scrollable).first);
            await tester.pumpAndSettle();
            await tester.tap(compact);
            await tester.pumpAndSettle();
            expect(attemptedWrites, 2);
            expect(jsonDecode(stored)['subscriptions'], groups);
            expect(jsonDecode(stored)['library'], original['library']);
            expect(client.requested, isEmpty);
            expect(starts, 0);
            await tester.pumpWidget(const SizedBox.shrink());
            return;
          }
          if (manualFirst) {
            await tester.pumpAndSettle();
            expect(client.requested, isEmpty);
            if (manualAfterDisconnect) {
              // This source is overdue but opening with an active VPN
              // suppresses the initial automatic refresh.
              state = 'disconnected';
              await messenger.handlePlatformMessage(
                events.name,
                events.codec.encodeSuccessEnvelope({'type': 'status', 'state': state}),
                null,
              );
              await tester.pumpAndSettle();
            }
            await tester.tap(find.byIcon(Icons.layers_outlined).last);
            await tester.pumpAndSettle();
            await tester.tap(find.text('Source 0'));
            await tester.pumpAndSettle();
            await tester.tap(find.byTooltip('Обновить'));
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 350));
          }
          expect(client.requested, [Uri.parse('https://unit.invalid/sub/0')]);
          expect(client.request.followRedirects, isFalse);
          expect(jsonDecode(stored)['library'], original['library']);
          if (scenario == _Refresh.disposeDuringRefresh) {
            await tester.pumpWidget(const SizedBox.shrink());
            await tester.pump();
            expect(client.forcedCloses, 1);
            client.reply.complete(_Reply(200, link));
            await tester.pump();
            expect(checked, 0);
            expect(attemptedWrites, 1);
            expect(jsonDecode(stored)['library'], original['library']);
            return;
          }
          if (!manualFirst) {
            await tester.tap(find.byIcon(Icons.layers_outlined).last);
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 450));
            await tester.tap(find.text('Source 0'));
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 350));
          }
          final refresh = find.widgetWithText(TextButton, 'Обновить все');
          expect(refresh, findsNothing);
          final manual = find.widgetWithIcon(IconButton, Icons.refresh);
          expect(tester.widget<IconButton>(manual).onPressed, isNull);
          await tester.tap(manual);
          await tester.pump();
          if (scenario == _Refresh.stopBatch || scenario == _Refresh.manualStopRetry) {
            await tester.tap(find.text('Стоп'));
            await tester.pump();
          }
          if (scenario == _Refresh.vpnStarted) {
            state = 'connected';
            await messenger.handlePlatformMessage(
              events.name,
              events.codec.encodeSuccessEnvelope({
                'type': 'status',
                'state': state,
              }),
              null,
            );
            await tester.pump();
          }
          if (scenario == _Refresh.timeout) {
            // Complete the delayed response only after the client deadline.
            await tester.pump(const Duration(seconds: 26));
            await tester.pumpAndSettle();
            expect(tester.widget<TextButton>(refresh).enabled, isTrue);
          }
          if (scenario == _Refresh.backgroundRoundTrip || scenario == _Refresh.manualResume) {
            tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
            await tester.pump();
            tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
            await tester.pump();
          }
          if (manualFirst || scenario == _Refresh.backgroundRoundTrip ||
              scenario == _Refresh.stopBatch || scenario == _Refresh.vpnStarted) {
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 350));
            expect(client.forcedCloses, 1, reason: 'release the request before any response');
            expect(find.text('Стоп'), findsNothing);
            expect(attemptedWrites, 1);
            expect(checked, 0);
            expect(clients, 1);
          }
          if (manualFirst) {
            // Retry before the discarded response arrives. The first request
            // must neither commit its result nor dismiss the new progress UI.
            expect(tester.widget<IconButton>(manual).onPressed, isNotNull);
            await tester.tap(manual);
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 350));
            expect(nextClient.requested, client.requested);
            expect(attemptedWrites, 2);
            client.reply.complete(_Reply(200, second));
            await tester.pump();
            expect(checked, 0);
            expect(find.text('Стоп'), findsOneWidget);
            expect(nextClient.forcedCloses, 0);
            nextClient.reply.complete(_Reply(200, link));
            await tester.pumpAndSettle();
            expect(nextClient.forcedCloses, 1);
            expect(checked, 1);
            expect(attemptedWrites, 3);
            expect(clients, 2);
            expect(starts, 0);
            final data = jsonDecode(stored);
            final library = data['library'];
            expect(library['selected'], original['library']['selected']);
            expect(library['items'].take(3).toList(), original['library']['items']);
            expect(library['items'], hasLength(4));
            expect(library['items'].last['label'], 'Delta');
            expect(data['subscriptions'].first['members'], [3]);
            expect(data['subscriptions'].last, groups.last);
            await tester.pumpWidget(const SizedBox.shrink());
            return;
          }
          final waitForCommit = scenario == _Refresh.staleNativeStatus ||
              scenario == _Refresh.cancelAtCommit;
          if (waitForCommit) {
            staleRead = pendingStatus = Completer<Map<String, String>>();
            profileCleared = Completer<void>();
          }
          client.reply.complete(switch (scenario) {
            _Refresh.coreRejectsOne || _Refresh.coreTimeout => _Reply(200, '$link\n$second'),
            _Refresh.expiredAndExhausted => _Reply(200, link, expired: true),
            _Refresh.partial || _Refresh.mixedResults => _Reply(200, '$link\ninvalid-record'),
            _Refresh.truncatedAtRecord => _Reply(200, link, metadata: {
              'content-length': ['${utf8.encode(link).length + 100}'],
            }),
            _Refresh.rangedResponse => _Reply(200, link, metadata: {
              'content-range': ['bytes 0-19/120'],
            }),
            _Refresh.decompressed => _Reply(200, link, metadata: {
              'content-encoding': ['gzip'],
              'content-length': ['130'],
            }),
            _Refresh.unavailable => _Reply(503, link),
            _Refresh.invalid => _Reply(200, 'not-a-subscription'),
            _ => _Reply(200, link),
          });
          if (multiple || scenario == _Refresh.pendingWrite) {
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 350));
            if (multiple) {
              expect(clients, 2);
              expect(nextClient.requested, [Uri.parse(groups.last['source']['url'])]);
              expect(find.text('Обновление 2 из 2'), findsOneWidget);
              if (scenario == _Refresh.stopDuringSecond) {
                await tester.tap(find.text('Стоп'));
                await tester.pump();
                expect(nextClient.forcedCloses, 1);
              }
              nextClient.reply.complete(_Reply(200, second));
            } else {
              expect(find.text('Сохранение серверов…'), findsOneWidget);
              expect(find.text('Стоп'), findsNothing);
              expect(jsonDecode(stored)['library'], original['library']);
              delayedWrite.complete();
            }
            await tester.pumpAndSettle();
            final snapshot = jsonDecode(stored);
            final library = snapshot['library'];
            final groupsAfter = snapshot['subscriptions'];
            expect(library['selected'], original['library']['selected']);
            expect(library['items'].take(3).toList(), original['library']['items']);
            if (scenario == _Refresh.mixedResults) {
              expect(library['items'], hasLength(5));
              expect(groupsAfter.first['members'], unorderedEquals([0, 1, 3]));
              expect(groupsAfter.last['members'], [4]);
              expect(find.textContaining('Полностью обновлено 1 из 2. Частично — 1.'), findsOneWidget);
              expect(attemptedWrites, 4);
            } else {
              expect(library['items'], hasLength(4));
              expect(groupsAfter.first['members'], [3]);
              expect(groupsAfter.last['members'], groups.last['members']);
              if (scenario == _Refresh.stopDuringSecond) {
                expect(find.textContaining('Сохранено 1 из 2.'), findsOneWidget);
                expect(attemptedWrites, 3);
              } else {
                expect(groupsAfter.last, groups.last);
                expect(attemptedWrites, 2);
              }
            }
            expect(starts, 0);
            await tester.pumpWidget(const SizedBox.shrink());
            return;
          }
          if (scenario == _Refresh.coreTimeout) {
            await tester.pump();
            expect(checked, 2);
            await tester.pump(const Duration(seconds: 6));
            await tester.pumpAndSettle();
            expect(attemptedWrites, 1);
            expect(tester.widget<TextButton>(refresh).enabled, isTrue);
            delayedCheck.complete();
          }
          if (waitForCommit) {
            await tester.pump();
            await tester.runAsync(() => profileCleared!.future.timeout(
              const Duration(seconds: 2),
            ));
            if (scenario == _Refresh.cancelAtCommit) {
              await tester.tap(find.text('Стоп'));
            } else {
              state = 'connected';
              await messenger.handlePlatformMessage(
                events.name,
                events.codec.encodeSuccessEnvelope({
                  'type': 'status',
                  'state': state,
                }),
                null,
              );
            }
            await tester.pump();
            staleRead!.complete({'state': 'disconnected'});
          }
          await tester.pumpAndSettle();
          expect(client.requested, hasLength(1));
          expect(starts, 0);
          final data = jsonDecode(stored);
          final library = data['library'];
          final after = data['subscriptions'];
          expect(after, hasLength(2));
          expect(after.last, groups.last);
          expect(library['selected'], original['library']['selected']);
          expect(
            library['items'].take(3).toList(),
            original['library']['items'],
          );
          expect(data['appRouting'], original['appRouting']);
          expect(data['networkOptions'], original['networkOptions']);
          expect(after.first['source']['lastAttempt'], isNotNull);
          if (scenario == _Refresh.backgroundRoundTrip) expect(checked, 0);
          if (scenario == _Refresh.coreRejectsOne) expect(checked, 2);
          if (scenario == _Refresh.partial || scenario == _Refresh.coreRejectsOne) {
            expect(find.textContaining('Обновлено частично'), findsOneWidget);
          }
          if (scenario == _Refresh.truncatedAtRecord || scenario == _Refresh.rangedResponse) {
            expect(checked, 0);
            expect(attemptedWrites, 1);
          }
          if (scenario == _Refresh.expiredAndExhausted) {
            expect(find.text('Срок подписки истёк'), findsOneWidget);
            expect(find.text('Лимит трафика исчерпан'), findsOneWidget);
            expect(find.text('Осталось 0 Б'), findsOneWidget);
          }
          final failedWrite = scenario == _Refresh.storageRefused ||
              scenario == _Refresh.storageError;
          if (failedWrite) {
            expect(attemptedWrites, 2);
            expect(find.text('Delta'), findsNothing);
            expect(find.text('Повторить'), findsNothing);
            expect(find.text('Demo alpha'), findsOneWidget);
            expect(find.text('Demo beta'), findsOneWidget);
          }
          if (scenario == _Refresh.timeout ||
              scenario == _Refresh.coreTimeout ||
              scenario == _Refresh.backgroundRoundTrip ||
              failedWrite ||
              scenario == _Refresh.cancelAtCommit ||
              scenario == _Refresh.truncatedAtRecord ||
              scenario == _Refresh.rangedResponse ||
              scenario == _Refresh.unavailable ||
              scenario == _Refresh.invalid ||
              scenario == _Refresh.stopBatch ||
              scenario == _Refresh.vpnStarted ||
              scenario == _Refresh.staleNativeStatus) {
            expect(library, original['library']);
            expect(after.first['members'], groups.first['members']);
            expect(
              after.first['source']['lastSuccess'],
              groups.first['source']['lastSuccess'],
            );
            expect(
              after.first['source']['usage'],
              groups.first['source']['usage'],
            );
          } else {
            expect(library['items'], hasLength(4));
            expect(library['items'].last['label'], 'Delta');
            expect(
              after.first['members'],
              unorderedEquals(scenario == _Refresh.partial ||
                  scenario == _Refresh.coreRejectsOne ? [0, 1, 3] : [3]),
            );
            expect(after.first['source']['usage']['total'], 50);
            expect(
              after.first['source']['lastSuccess'],
              isNot(groups.first['source']['lastSuccess']),
            );
          }
          expect(
            tester.widget<TextButton>(refresh).enabled,
            state == 'disconnected',
          );
          await tester.pumpWidget(const SizedBox.shrink());

          // The stopped batch intentionally has one more source due. All
          // other cases should reopen from disk without starting a new read.
          if (scenario != _Refresh.stopBatch) {
            state = 'disconnected';
            await tester.pumpWidget(const TTApp());
            await tester.pumpAndSettle();
            expect(find.text('Demo beta'), findsOneWidget);
            expect(find.text('Demo alpha'), findsOneWidget);
            expect(find.text('Demo gamma'), findsOneWidget);
            expect(client.requested, hasLength(1));
            expect(jsonDecode(stored), data);
            if (scenario == _Refresh.expiredAndExhausted) {
              await tester.tap(find.byIcon(Icons.layers_outlined).last);
              await tester.pumpAndSettle();
              expect(find.text('Срок подписки истёк'), findsOneWidget);
              expect(find.text('Лимит трафика исчерпан'), findsOneWidget);
              expect(find.text('Осталось 0 Б'), findsOneWidget);
            }
            expect(starts, 0);
            await tester.pumpWidget(const SizedBox.shrink());
          }
        }, createHttpClient: (_) => ++clients == 1 ? client : nextClient);
      },
    );
  }
}
