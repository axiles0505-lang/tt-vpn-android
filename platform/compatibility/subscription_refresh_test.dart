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
import 'package:tt_vpn/subscription_usage.dart';

class _Headers extends Fake implements HttpHeaders {
  _Headers({this.expired = false});
  final bool expired;
  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {}

  @override
  List<String>? operator [](String name) => name == 'subscription-userinfo'
      ? [expired ? 'upload=49; download=2; total=50; expire=1'
                 : 'upload=1; download=2; total=50']
      : null;
}

class _Reply extends Stream<List<int>> implements HttpClientResponse {
  _Reply(this.statusCode, this.body, {bool expired = false})
      : headers = _Headers(expired: expired);
  @override
  final int statusCode;
  final String body;
  @override
  final _Headers headers;
  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int>)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) => Stream.value(utf8.encode(body)).listen(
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
  Future<HttpClientResponse> close() => reply;
}

class _Client extends Fake implements HttpClient {
  final requested = <Uri>[];
  final reply = Completer<HttpClientResponse>();
  late _Request request;
  @override
  Duration? connectionTimeout;
  @override
  Future<HttpClientRequest> getUrl(Uri url) async {
    requested.add(url);
    if (url.host != 'unit.invalid' || requested.length != 1) {
      throw StateError('Unexpected HTTP request');
    }
    return request = _Request(reply.future);
  }

  @override
  void close({bool force = false}) {}
}

enum _Refresh {
  complete,
  partial,
  coreRejectsOne,
  coreTimeout,
  expiredAndExhausted,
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

  for (final scenario in _Refresh.values) {
    testWidgets(
      'first automatic subscription refresh after 0.14.3: ${scenario.name}',
      (tester) async {
        final client = _Client();
        final original = jsonDecode(fixture);
        final groups = original['subscriptions'] as List;
        groups.first['source']['autoRefresh'] = true;
        groups.first['source']['lastAttempt'] = null;
        if (scenario == _Refresh.stopBatch) {
          groups.last['source']['autoRefresh'] = true;
          groups.last['source']['lastAttempt'] = null;
        }
        var stored = jsonEncode(original);
        var attemptedWrites = 0;
        var checked = 0;
        final delayedCheck = Completer<void>();
        var starts = 0;
        var state = 'disconnected';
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
          expect(client.requested, [Uri.parse('https://unit.invalid/sub/0')]);
          expect(client.request.followRedirects, isFalse);
          expect(jsonDecode(stored)['library'], original['library']);
          await tester.tap(find.byIcon(Icons.layers_outlined).last);
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 450));
          final refresh = find.widgetWithText(TextButton, 'Обновить все');
          expect(refresh, findsNothing);
          await tester.tap(find.text('Source 0'));
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 350));
          final manual = find.widgetWithIcon(IconButton, Icons.refresh);
          expect(tester.widget<IconButton>(manual).onPressed, isNull);
          await tester.tap(manual);
          await tester.pump();
          if (scenario == _Refresh.stopBatch) {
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
          if (scenario == _Refresh.backgroundRoundTrip) {
            tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
            await tester.pump();
            tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
            await tester.pump();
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
            _Refresh.partial => _Reply(200, '$link\ninvalid-record'),
            _Refresh.unavailable => _Reply(503, link),
            _Refresh.invalid => _Reply(200, 'not-a-subscription'),
            _ => _Reply(200, link),
          });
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
        }, createHttpClient: (_) => client);
      },
    );
  }
}
