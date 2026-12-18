// UI tests for the disposable slot, with no socket, Android device or real profile.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/language.dart';
import 'package:tt_vpn/main.dart';
import 'package:tt_vpn/pairing_dialog.dart';
import 'package:tt_vpn/profile_library.dart';

class _Headers extends Fake implements HttpHeaders {
  @override
  ContentType? contentType;
  @override
  String? value(String name) =>
      name == 'subscription-userinfo' ? 'expire=253402300799' : null;
  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {}
}

class _Reply extends Fake implements HttpClientResponse {
  _Reply(String body, ContentType type) : data = utf8.encode(body) {
    headers.contentType = type;
  }
  final List<int> data;
  @override
  final headers = _Headers();
  @override
  int get statusCode => 200;
  @override
  int get contentLength => data.length;
  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int>)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) => Stream.value(data).listen(
    onData,
    onError: onError,
    onDone: onDone,
    cancelOnError: cancelOnError,
  );
}

class _Request extends Fake implements HttpClientRequest {
  _Request(this.reply);
  final _Reply reply;
  @override
  final headers = _Headers();
  @override
  bool followRedirects = true;
  @override
  bool persistentConnection = true;
  @override
  int contentLength = 0;
  @override
  void add(List<int> data) {}
  @override
  Future<HttpClientResponse> close() async => reply;
}

String _fixture(int count) {
  final random = Random.secure();
  return base64Url
      .encode(List.generate(count, (_) => random.nextInt(256)))
      .replaceAll('=', '');
}

class _LocalStore extends Fake implements HttpClient {
  final grant = _fixture(32);
  var requests = 0;
  var closed = false;
  @override
  Duration? connectionTimeout;
  @override
  set findProxy(String Function(Uri)? f) {}
  @override
  void close({bool force = false}) => closed = true;
  @override
  Future<HttpClientRequest> openUrl(String method, Uri url) async {
    final exchange = requests++ == 0;
    final path = exchange ? '/v1/device/exchange' : '/v1/me/feed';
    if (closed ||
        requests > 3 ||
        url != Uri.http('127.0.0.1:38740', path) ||
        method != (exchange ? 'POST' : 'GET')) {
      throw StateError('Unexpected demo request');
    }
    return _Request(
      exchange
          ? _Reply(jsonEncode({'token': grant}), ContentType.json)
          : _Reply(
              'hy2://synthetic@ams.invalid:443#${Uri.encodeComponent("Нидерланды")}',
              ContentType.text,
            ),
    );
  }
}

enum _Case { accept, storageFailure, background, staleStatus }

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const native = MethodChannel('dev.idy.sing_box_flutter/methods');
  const events = MethodChannel('dev.idy.sing_box_flutter/events');
  const bridge = MethodChannel('com.ttvpn.platform/widget');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final fixture = File('../compatibility/profiles-0.14.3.json')
      .readAsStringSync();

  for (final language in AppLanguage.values) {
    testWidgets(
      'large-text pairing via accessibility actions: ${language.name}',
      (tester) async {
        final old = appLanguage.value;
        appLanguage.value = language;
        addTearDown(() => appLanguage.value = old);
        tester.view.physicalSize = const Size(360, 780);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final client = _LocalStore();
        var cancelled = false;
        await HttpOverrides.runZoned(() async {
          await tester.pumpWidget(
            MaterialApp(
              builder: (context, child) => MediaQuery(
                data: MediaQuery.of(context)
                    .copyWith(textScaler: TextScaler.linear(1.6)),
                child: child!,
              ),
              home: Scaffold(
                body: Builder(
                  builder: (context) => TextButton(
                    onPressed: () async {
                      final result = await showDialog<ProfileLibrary>(
                        context: context,
                        builder: (_) => PairingDialog(
                          existing: 0,
                          stage: (_) async =>
                              throw StateError('Unexpected import'),
                        ),
                      );
                      cancelled = result == null;
                    },
                    child: const Text('Open'),
                  ),
                ),
              ),
            ),
          );
          await tester.tap(find.text('Open'));
          await tester.pumpAndSettle();
          final field = find.byType(EditableText);
          await tester.ensureVisible(field);
          // This is intentionally invalid and contains no part of a real grant.
          await tester.enterText(field, 'invalid');
          await tester.pump(const Duration(seconds: 2));
          final input = tester.semantics.find(field);
          expect(input.flagsCollection.isTextField, isTrue);
          expect(input.flagsCollection.isObscured, isTrue);
          expect(input.value.contains('invalid'), isFalse);
          final preview = find.semantics.byLabel(
            tt('Показать серверы', 'Preview servers'),
          );
          expect(preview.evaluate().single.flagsCollection.isButton, isTrue);
          tester.semantics.tap(preview);
          await tester.pumpAndSettle();
          final message = find.textContaining(tt('Введите код', 'Enter TT-'));
          await tester.ensureVisible(message);
          await tester.pumpAndSettle();
          expect(
            tester.semantics.find(message).flagsCollection.isLiveRegion,
            isTrue,
          );
          tester.semantics.tap(find.semantics.byLabel(tt('Отмена', 'Cancel')));
          await tester.pumpAndSettle();
          expect(cancelled, isTrue);
          expect(client.requests, 0);
          expect(client.closed, isTrue);
          expect(find.byType(PairingDialog), findsNothing);
          await tester.pumpWidget(const SizedBox.shrink());
        }, createHttpClient: (_) => client);
      },
    );
  }

  for (final scenario in _Case.values) {
    testWidgets('pairing with a 0.14.3 library: ${scenario.name}', (
      tester,
    ) async {
      final code = _fixture(24);
      final client = _LocalStore();
      var stored = fixture;
      var writes = 0, starts = 0;
      final protection = <bool>[];
      Completer<Map<String, String>>? pending;
      var waiting = false;
      var storedCredentials = false;
      messenger.setMockMethodCallHandler(events, (_) async => null);
      messenger.setMockMethodCallHandler(native, (call) async {
        if (call.method == 'getVersion') return 'synthetic';
        if (call.method == 'getStatus') {
          if (pending != null) {
            waiting = true;
            return pending!.future;
          }
          return {'state': 'disconnected'};
        }
        if (call.method == 'start' || call.method == 'requestPermission')
          starts++;
        return null;
      });
      messenger.setMockMethodCallHandler(bridge, (call) async {
        if (call.method == 'loadProfiles') return stored;
        if (call.method == 'saveProfiles') {
          writes++;
          final data = call.arguments as String;
          storedCredentials |=
              data.contains(code) || data.contains(client.grant);
          if (scenario == _Case.storageFailure) return false;
          stored = data;
        }
        if (call.method == 'protectScreen')
          protection.add(call.arguments as bool);
        if (call.method == 'listApps')
          return [
            {'package': 'example.app.synthetic', 'label': 'Demo'},
          ];
        if (call.method == 'vpnProtectionStatus') return <String, bool?>{};
        if (call.method == 'readTraffic') return null;
        return true;
      });
      addTearDown(() {
        for (final channel in [native, events, bridge]) {
          messenger.setMockMethodCallHandler(channel, null);
        }
      });
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      tester.view.physicalSize = const Size(440, 960);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      // The app remains busy while the modal is open and while the stale-state
      // mock is deliberately pending. Pump a bounded transition, then assert
      // the expected UI or callback instead of waiting for no scheduled frames.
      Future<void> advancePairingFrame() async {
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 400));
        await tester.pump();
      }

      await HttpOverrides.runZoned(() async {
        await tester.pumpWidget(const TTApp());
        await tester.pumpAndSettle();
        await tester.tap(find.byIcon(Icons.layers_outlined).last);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Код TT VPN · демо'));
        await advancePairingFrame();
        expect(find.text('Код кабинета'), findsOneWidget);
        expect(protection, [true]);
        final field = find.byType(TextField);
        expect(tester.widget<TextField>(field).obscureText, isTrue);
        await tester.enterText(field, 'TT-$code');
        await tester.tap(find.text('Показать серверы'));
        await advancePairingFrame();
        expect(find.text('TT Demo · Нидерланды'), findsOneWidget);
        expect(writes, 0);
        if (scenario == _Case.background) {
          tester.binding.handleAppLifecycleStateChanged(
            AppLifecycleState.inactive,
          );
          await tester.pumpAndSettle();
          tester.binding.handleAppLifecycleStateChanged(
            AppLifecycleState.resumed,
          );
        } else {
          if (scenario == _Case.staleStatus)
            pending = Completer<Map<String, String>>();
          await tester.tap(find.text('Импортировать'));
          await advancePairingFrame();
          if (scenario == _Case.staleStatus) {
            expect(waiting, isTrue);
            await messenger.handlePlatformMessage(
              events.name,
              events.codec.encodeSuccessEnvelope({
                'type': 'status',
                'state': 'connected',
              }),
              null,
            );
            await tester.pump();
            pending!.complete({'state': 'disconnected'});
          }
        }
        await tester.pumpAndSettle();
        expect(client.closed, isTrue);
        expect(protection, [true, false]);
        expect(client.requests, scenario == _Case.background ? 2 : 3);
        expect(starts, 0);
        expect(storedCredentials, isFalse);
        expect(
          writes,
          scenario == _Case.accept || scenario == _Case.storageFailure ? 1 : 0,
        );
        if (scenario == _Case.accept) {
          final before = jsonDecode(fixture);
          final after = jsonDecode(stored);
          expect(after['library']['items'], hasLength(4));
          expect(
            after['library']['items'].take(3).toList(),
            before['library']['items'],
          );
          expect(after['library']['selected'], before['library']['selected']);
          expect(after['subscriptions'], before['subscriptions']);
          expect(after['appRouting'], before['appRouting']);
        } else {
          expect(stored == fixture, isTrue);
          if (scenario == _Case.storageFailure) {
            expect(
              find.textContaining('Не удалось завершить импорт'),
              findsWidgets,
            );
          }
        }
        await tester.tap(find.byIcon(Icons.power_settings_new).last);
        await tester.pumpAndSettle();
        expect(find.text('Demo beta'), findsOneWidget);
        expect(
          find.textContaining(
            scenario == _Case.accept ? 'Все серверы · 4' : 'Все серверы · 3',
          ),
          findsOneWidget,
        );
        expect(starts, 0);
        await tester.pumpWidget(const SizedBox.shrink());
      }, createHttpClient: (_) => client);
    });
  }
}
