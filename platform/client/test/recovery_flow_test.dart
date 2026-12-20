import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/main.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/saved_subscription.dart';
import 'package:tt_vpn/subscription_batch.dart';
import 'package:tt_vpn/subscription_catalog.dart';

const startupError = {
  'state': 'error',
  'message': 'The native core did not establish the Android VPN tunnel.',
};
const networkError = {
  'state': 'error',
  'message': 'Android could not update the VPN network path.',
};
const connected = {'state': 'connected'};
const disconnected = {'state': 'disconnected'};
const revoked = {
  'state': 'error',
  'message': 'Android revoked VPN permission.'
};

// Hold connection establishment open even after close(), like a platform
// lookup which reports its result after the app has switched sessions.
class _PendingProbe extends Fake implements HttpClient {
  final ready = Completer<HttpClientRequest>();
  int forced = 0;
  @override
  Duration? connectionTimeout;
  @override
  Future<HttpClientRequest> getUrl(Uri url) {
    expect(url, Uri.https('api64.ipify.org', '/', {'format': 'json'}));
    return ready.future;
  }

  @override
  void close({bool force = false}) {
    if (force) forced++;
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const native = MethodChannel('dev.idy.sing_box_flutter/methods');
  const events = MethodChannel('dev.idy.sing_box_flutter/events');
  const bridge = MethodChannel('com.ttvpn.platform/widget');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

  late Map<String, String> status, startResult;
  late int starts, permissions;
  late bool enabled;
  late bool alternate, rejectWrite, pauseWidget;
  late int stops, writes;
  late bool autoProbe;
  final probes = <_PendingProbe>[];
  int? closesAtStop;
  String? saved;
  Completer<bool>? permissionResult;
  Completer<void>? stopResult, startAck;
  late int copies;
  Completer<Map<String, String>>? pending;
  String? failure;

  String snapshot() {
    final library = ProfileLibrary();
    if (alternate) {
      library.add('Alternate',
          parseSubscriptionBatch('hy2://synthetic@alternate.invalid:443')
              .profiles.single.config);
    }
    final selected = library.add(
        'Demo',
        parseSubscriptionBatch('hy2://synthetic@demo.invalid:443')
            .profiles
            .single
            .config);
    final sources = SubscriptionCatalog()
      ..put(SavedSubscription(Uri.parse('https://unit.invalid/sub')),
          members: [selected]);
    return jsonEncode({
      'autoProbe': autoProbe,
      'autoProbePolicy': 3,
      'autoRecovery': enabled,
      'library': library.snapshot(),
      'subscriptions': sources.snapshot(library),
    });
  }

  setUp(() {
    status = disconnected;
    startResult = startupError;
    starts = permissions = 0;
    stops = writes = 0;
    autoProbe = false;
    probes.clear();
    closesAtStop = null;
    alternate = rejectWrite = false;
    pauseWidget = true;
    saved = null;
    permissionResult = null;
    stopResult = startAck = null;
    copies = 0;
    enabled = true;
    failure = null;
    pending = null;
    messenger.setMockMethodCallHandler(events, (_) async => null);
    messenger.setMockMethodCallHandler(native, (call) async {
      switch (call.method) {
        case 'getVersion':
          return 'synthetic';
        case 'getStatus':
          final read = pending;
          if (read != null) {
            pending = null;
            return read.future;
          }
          return status;
        case 'requestPermission':
          permissions++;
          if (permissionResult != null) return permissionResult!.future;
          return true;
        case 'start':
          starts++;
          if (failure != null) throw PlatformException(code: failure!);
          if (startAck != null) {
            await startAck!.future;
            return null;
          }
          status = startResult;
          return null;
        case 'stop':
          closesAtStop = probes.isEmpty ? null : probes.last.forced;
          stops++;
          if (stopResult != null) await stopResult!.future;
          status = disconnected;
      }
      return null;
    });
    messenger.setMockMethodCallHandler(bridge, (call) async {
      if (call.method == 'copySensitive') copies++;
      if (call.method == 'loadProfiles') return saved ?? snapshot();
      if (call.method == 'selectProfile' && call.arguments == null) {
        return pauseWidget;
      }
      if (call.method == 'saveProfiles') {
        writes++;
        if (rejectWrite) return false;
        saved = call.arguments as String;
      }
      if (call.method == 'vpnProtectionStatus') return <String, bool?>{};
      if (call.method == 'readTraffic') return null;
      return true;
    });
  });

  tearDown(() {
    for (final channel in [native, events, bridge]) {
      messenger.setMockMethodCallHandler(channel, null);
    }
  });

  Future<void> emit(WidgetTester tester, Map<String, String> value) async {
    status = value;
    await messenger.handlePlatformMessage(events.name,
        events.codec.encodeSuccessEnvelope({'type': 'status', ...value}), null);
    await tester.pump();
  }

  Future<void> launch(WidgetTester tester, {bool awaitingConsent = false}) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    tester.view.physicalSize = const Size(400, 850);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(const TTApp());
    await tester.pumpAndSettle();
    expect(starts, 0);
    await tester.tap(find.byIcon(Icons.power_settings_new_rounded));
    await tester.pump();
    // Flush the EventChannel cancellation in the platform zone before reinitializing.
    await tester.runAsync(() => Future<void>.delayed(Duration.zero));
    if (awaitingConsent) {
      await tester.pump(const Duration(milliseconds: 300));
    } else {
      await tester.pumpAndSettle();
    }
    expect(permissions, 1);
    expect(starts, awaitingConsent ? 0 : 1);
  }

  Future<void> finish(WidgetTester tester, int count) async {
    await tester.pump(const Duration(seconds: 30));
    await tester.pumpAndSettle();
    expect(starts, count);
    expect(permissions, 1);
    await tester.pumpWidget(const SizedBox.shrink());
  }

  Future<void> switchDialog(WidgetTester tester) async {
    startResult = connected;
    alternate = true;
    await launch(tester);
    final other = find.text('Alternate');
    await tester.ensureVisible(other);
    await tester.pumpAndSettle();
    await tester.tap(other);
    await tester.pumpAndSettle();
    expect(find.text('Сменить сервер?'), findsOneWidget);
  }

  Future<void> confirmSwitch(WidgetTester tester) async {
    await tester.tap(find.text('Переподключиться'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 450));
  }

  Future<void> withProbes(Future<void> Function() body) =>
      HttpOverrides.runZoned(body, createHttpClient: (_) {
        final client = _PendingProbe();
        probes.add(client);
        return client;
      });

  testWidgets('switch closes old HTTPS before stop and starts a fresh check',
      (tester) => withProbes(() async {
    autoProbe = true;
    await switchDialog(tester);
    await tester.pump(const Duration(seconds: 1));
    final old = probes.single;
    expect(old.forced, 0);
    await confirmSwitch(tester);
    expect(closesAtStop, 1);
    expect(starts, 2);
    await tester.pump(const Duration(seconds: 1));
    expect(probes, hasLength(2));
    old.ready.completeError(const SocketException('late synthetic response'));
    await tester.pump(const Duration(seconds: 3));
    expect(probes, hasLength(2));
    expect(probes.last.forced, 0);
    expect(find.text('Остановить проверку'), findsOneWidget);
    expect(find.textContaining('HTTPS-сервис недоступен'), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
    expect(probes.last.forced, 1);
  }));

  testWidgets('manual stop cancels a probe without stopping VPN or retrying',
      (tester) => withProbes(() async {
    startResult = connected;
    await launch(tester);
    await tester.tap(find.text('Проверить интернет'));
    await tester.pump();
    final old = probes.single;
    await tester.tap(find.text('Остановить проверку'));
    await tester.pump();
    expect(old.forced, 1);
    expect(find.text('Проверить интернет'), findsOneWidget);
    await tester.tap(find.text('Проверить интернет'));
    await tester.pump();
    expect(probes, hasLength(2));
    old.ready.completeError(const SocketException('late synthetic response'));
    await tester.pump();
    expect(probes.last.forced, 0);
    await tester.tap(find.text('Остановить проверку'));
    await tester.pump(const Duration(seconds: 20));
    expect(probes.last.forced, 1);
    expect(stops, 0);
    expect(probes, hasLength(2));
    expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
    await finish(tester, 1);
  }));

  testWidgets('cancelling during startup backoff prevents the next request',
      (tester) => withProbes(() async {
    startResult = connected;
    autoProbe = true;
    await launch(tester);
    await tester.pump(const Duration(seconds: 1));
    probes.single.ready.completeError(const SocketException('synthetic outage'));
    await tester.pump();
    expect(probes.single.forced, 1);
    await tester.tap(find.text('Остановить проверку'));
    await tester.pump();
    await emit(tester, connected);
    await tester.pump(const Duration(seconds: 20));
    expect(probes, hasLength(1));
    expect(find.text('Проверить интернет'), findsOneWidget);
    expect(stops, 0);
    await finish(tester, 1);
  }));

  for (final leave in [false, true]) {
    testWidgets('stop automatic probe on ${leave ? "background" : "revocation"}',
        (tester) => withProbes(() async {
      startResult = connected;
      autoProbe = true;
      await launch(tester);
      await tester.pump(const Duration(seconds: 1));
      final old = probes.single;
      if (leave) {
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      } else {
        await emit(tester, revoked);
      }
      expect(old.forced, 1);
      old.ready.completeError(const SocketException('late synthetic response'));
      await tester.pump(const Duration(seconds: 15));
      expect(probes, hasLength(1));
      expect(stops, 0);
      if (leave) {
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
        await tester.pump();
        await tester.pump(const Duration(seconds: 1));
        expect(probes, hasLength(2));
        await tester.tap(find.text('Остановить проверку'));
        await tester.pump(const Duration(seconds: 20));
        expect(probes, hasLength(2));
        expect(probes.last.forced, 1);
      }
      await finish(tester, 1);
    }));
  }

  void originalSelection() {
    expect(writes, 0);
    expect(saved, isNull);
    expect(find.descendant(of: find.byType(ListTile), matching: find.text('Alternate')),
        findsOneWidget);
  }

  testWidgets('idle selection requires storage and never starts the VPN',
      (tester) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    alternate = true;
    await tester.pumpWidget(const TTApp());
    await tester.pumpAndSettle();
    for (final refuse in [true, false]) {
      rejectWrite = refuse;
      final other = find.text('Alternate');
      await tester.ensureVisible(other);
      await tester.pumpAndSettle();
      await tester.tap(other);
      await tester.pumpAndSettle();
      if (refuse) {
        expect(saved, isNull);
        expect(find.descendant(of: find.byType(ListTile), matching: other), findsOneWidget);
      } else {
        expect(jsonDecode(saved!)['library']['selected'], 0);
        expect(find.descendant(of: find.byType(ListTile), matching: find.text('Demo')), findsOneWidget);
      }
    }
    expect(writes, 2);
    expect(stops + starts + permissions, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('a confirmed stop permits exactly one switch and saves selection',
      (tester) async {
    await switchDialog(tester);
    await confirmSwitch(tester);
    await tester.pumpAndSettle();
    expect(stops, 1);
    expect(writes, 1);
    final library = jsonDecode(saved!)['library'];
    expect(library['items'][library['selected']]['label'], 'Alternate');
    expect(library['items'], hasLength(2));
    expect(starts, 2);
    expect(permissions, 2);
    expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final event in [connected, revoked]) {
    testWidgets('a late stop reply cannot override ${event["state"]} during a switch',
        (tester) async {
      await switchDialog(tester);
      final read = pending = Completer<Map<String, String>>();
      await confirmSwitch(tester);
      expect(stops, 1);
      expect(pending, isNull);
      await emit(tester, event);
      read.complete(disconnected);
      await tester.pumpAndSettle();
      originalSelection();
      expect(find.text(event == connected ? 'VPN ПОДКЛЮЧЁН' : 'ОШИБКА ПОДКЛЮЧЕНИЯ'),
          findsOneWidget);
      await finish(tester, 1);
    });
  }

  testWidgets('a changed session invalidates an open switch confirmation',
      (tester) async {
    await switchDialog(tester);
    await emit(tester, disconnected);
    await emit(tester, connected);
    await confirmSwitch(tester);
    await tester.pumpAndSettle();
    expect(stops, 0);
    originalSelection();
    await finish(tester, 1);
  });

  for (final event in [connected, revoked]) {
    testWidgets('a new ${event["state"]} during stop invalidates the entire switch',
        (tester) async {
      await switchDialog(tester);
      final stop = stopResult = Completer<void>();
      await confirmSwitch(tester);
      expect(stops, 1);
      await emit(tester, event);
      stop.complete(); // The old stop completes with a stale disconnected snapshot.
      await tester.pumpAndSettle();
      originalSelection();
      expect(find.text(event == connected ? 'VPN ПОДКЛЮЧЁН' : 'ОШИБКА ПОДКЛЮЧЕНИЯ'),
          findsOneWidget);
      await finish(tester, 1);
    });
  }

  testWidgets('expected stopping events still allow a confirmed handoff',
      (tester) async {
    await switchDialog(tester);
    final stop = stopResult = Completer<void>();
    await confirmSwitch(tester);
    await emit(tester, {'state': 'disconnecting'});
    await emit(tester, disconnected);
    stop.complete();
    await tester.pumpAndSettle();
    expect(starts, 2);
    expect(writes, 1);
    expect(jsonDecode(saved!)['library']['selected'], 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final failOld in [false, true]) {
    testWidgets('only the last foreground visit can confirm status (error $failOld)',
        (tester) async {
      startResult = connected;
      await launch(tester);
      Future<void> resume() async {
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
        await tester.pump();
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
        await tester.pump();
      }
      final old = pending = Completer<Map<String, String>>();
      await resume();
      expect(pending, isNull);
      final latest = pending = Completer<Map<String, String>>();
      await resume();
      expect(pending, isNull);
      if (failOld) {
        old.completeError(PlatformException(code: 'stale'));
      } else {
        old.complete(disconnected);
      }
      await tester.pump();
      expect(find.text('СТАТУС VPN НЕ ПОДТВЕРЖДЁН'), findsOneWidget);
      latest.complete(connected);
      await tester.pumpAndSettle();
      expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
      await finish(tester, 1);
    });
  }

  testWidgets('late foreground read cannot undo a newer return and revocation',
      (tester) async {
    startResult = connected;
    await launch(tester);
    final read = pending = Completer<Map<String, String>>();
    for (final _ in [1, 2]) {
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      await tester.pump();
      status = revoked;
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();
    }
    read.complete(connected);
    await tester.pumpAndSettle();
    expect(find.text('ОШИБКА ПОДКЛЮЧЕНИЯ'), findsOneWidget);
    await finish(tester, 1);
  });

  testWidgets('widget refusal keeps the running session and selection',
      (tester) async {
    await switchDialog(tester);
    pauseWidget = false;
    await confirmSwitch(tester);
    await tester.pumpAndSettle();
    expect(stops, 0);
    expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
    originalSelection();
    await finish(tester, 1);
  });

  testWidgets('storage refusal does not publish or start the new profile',
      (tester) async {
    await switchDialog(tester);
    rejectWrite = true;
    await confirmSwitch(tester);
    await tester.pumpAndSettle();
    expect(stops, 1);
    expect(writes, 1);
    expect(saved, isNull);
    expect(find.text('VPN ОТКЛЮЧЁН'), findsOneWidget);
    expect(find.descendant(of: find.byType(ListTile), matching: find.text('Alternate')),
        findsOneWidget);
    await finish(tester, 1);
  });

  testWidgets('a stop timeout releases controls without a delayed restart',
      (tester) async {
    await switchDialog(tester);
    final stop = stopResult = Completer<void>();
    await confirmSwitch(tester);
    await tester.pump(const Duration(seconds: 13));
    await tester.pumpAndSettle();
    expect(stops, 1);
    expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
    originalSelection();
    stop.complete();
    await emit(tester, disconnected);
    await finish(tester, 1);
  });

  testWidgets('a permission result cannot restart after a newer revocation',
      (tester) async {
    await switchDialog(tester);
    final consent = permissionResult = Completer<bool>();
    await confirmSwitch(tester);
    expect(permissions, 2);
    await emit(tester, revoked);
    consent.complete(true);
    await tester.pumpAndSettle();
    await tester.pump(const Duration(seconds: 30));
    expect(starts, 1);
    expect(find.text('ОШИБКА ПОДКЛЮЧЕНИЯ'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('consent while minimized cannot start or defer a VPN launch',
      (tester) async {
    final consent = permissionResult = Completer<bool>();
    await launch(tester, awaitingConsent: true);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    consent.complete(true);
    await tester.pump();
    await tester.pump(const Duration(seconds: 5));
    expect(starts, 0);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    await finish(tester, 0);
  });

  for (final onReturn in [disconnected, connected, revoked]) {
    testWidgets('permission prompt can precede resume with ${onReturn["state"]}',
        (tester) async {
      startResult = connected;
      final consent = permissionResult = Completer<bool>();
      await launch(tester, awaitingConsent: true);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      consent.complete(true);
      await tester.pump();
      expect(starts, 0);
      status = onReturn;
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(find.text(onReturn == revoked ? 'ОШИБКА ПОДКЛЮЧЕНИЯ' : 'VPN ПОДКЛЮЧЁН'),
          findsOneWidget);
      await finish(tester, onReturn == disconnected ? 1 : 0);
    });
  }

  testWidgets('permission after resume still requires a current idle status',
      (tester) async {
    final consent = permissionResult = Completer<bool>();
    await launch(tester, awaitingConsent: true);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    final read = pending = Completer<Map<String, String>>();
    consent.complete(true);
    await tester.pump();
    expect(starts, 0);
    expect(pending, isNull);
    await emit(tester, revoked);
    read.complete(disconnected);
    await tester.pumpAndSettle();
    expect(find.text('ОШИБКА ПОДКЛЮЧЕНИЯ'), findsOneWidget);
    await finish(tester, 0);
  });

  testWidgets('network monitor failure retries only the user-started session',
      (tester) async {
    startResult = connected;
    await launch(tester);
    await emit(tester, networkError);
    expect(find.textContaining('Повторная попытка 1/3'), findsOneWidget);
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
    await finish(tester, 2);
  });

  testWidgets('a stale status reply cannot replace a newer connected event',
      (tester) async {
    await launch(tester);
    final read = pending = Completer<Map<String, String>>();
    await tester.pump(const Duration(seconds: 2));
    expect(pending, isNull);
    await emit(tester, connected);
    read.complete(startupError);
    await tester.pumpAndSettle();
    expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
    await finish(tester, 1);
  });

  testWidgets('cancel is available during the pending status check',
      (tester) async {
    await launch(tester);
    final read = pending = Completer<Map<String, String>>();
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(pending, isNull);
    await tester.tap(find.textContaining('отменить'));
    read.complete(startupError);
    await tester.pumpAndSettle();
    await finish(tester, 1);
  });

  testWidgets('three failed retries release the subscription refresh control',
      (tester) async {
    await launch(tester);
    for (final seconds in [2, 5, 10]) {
      await tester.pump(Duration(seconds: seconds));
      await tester.pumpAndSettle();
    }
    expect(starts, 4);
    expect(find.textContaining('Повторная попытка'), findsNothing);
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    final refresh = tester
        .widget<TextButton>(find.widgetWithText(TextButton, 'Обновить все'));
    expect(refresh.enabled, isTrue);
    await finish(tester, 4);
  });

  testWidgets('no replay of pending retry after leaving the foreground',
      (tester) async {
    await launch(tester);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    await tester.pump(const Duration(seconds: 4));
    expect(starts, 1);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    await finish(tester, 1);
  });

  testWidgets(
      'permission loss on native start is terminal without another prompt',
      (tester) async {
    await launch(tester);
    failure = 'permission_required';
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    await finish(tester, 2);
  });

  testWidgets('revocation cancels the queued timer', (tester) async {
    await launch(tester);
    await emit(tester, revoked);
    expect(find.textContaining('Повторная попытка'), findsNothing);
    await finish(tester, 1);
  });

  testWidgets('a successful native handoff cancels a stale countdown',
      (tester) async {
    await launch(tester);
    await emit(tester, connected);
    expect(find.textContaining('Повторная попытка'), findsNothing);
    await finish(tester, 1);
  });

  testWidgets('a late read after revocation cannot start a second tunnel',
      (tester) async {
    await launch(tester);
    final read = pending = Completer<Map<String, String>>();
    await tester.pump(const Duration(seconds: 2));
    expect(pending, isNull);
    await emit(tester, revoked);
    read.complete(startupError);
    await tester.pumpAndSettle();
    expect(find.textContaining('отменить'), findsNothing);
    await finish(tester, 1);
  });

  testWidgets('timeout terminates the check and ignores a late answer',
      (tester) async {
    await launch(tester);
    final read = pending = Completer<Map<String, String>>();
    await tester.pump(const Duration(seconds: 2));
    expect(pending, isNull);
    status = connected;
    await tester.pump(const Duration(seconds: 6));
    await tester.pumpAndSettle();
    read.complete(startupError);
    await tester.pumpAndSettle();
    expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
    await finish(tester, 1);
  });

  testWidgets('user can cancel the timer before any preparation',
      (tester) async {
    await launch(tester);
    await tester.tap(find.textContaining('Повторная попытка 1/3'));
    await tester.pumpAndSettle();
    await emit(tester, startupError);
    await finish(tester, 1);
  });

  testWidgets('an idle service during a check is a stop, never a new attempt',
      (tester) async {
    await launch(tester);
    status = disconnected;
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(find.text('VPN ОТКЛЮЧЁН'), findsOneWidget);
    await finish(tester, 1);
  });

  for (final fail in [true, false]) {
    testWidgets('favorite while connected preserves the active session and retry ($fail)',
        (tester) async {
      startResult = connected;
      rejectWrite = fail;
      await launch(tester);
      final add = find.byTooltip('В избранное');
      await tester.ensureVisible(add);
      await tester.pumpAndSettle();
      await tester.tap(add);
      await tester.pumpAndSettle();
      expect(writes, 1);
      expect(starts, 1);
      expect(stops, 0);
      expect(find.byTooltip(fail ? 'В избранное' : 'Убрать из избранного'), findsOneWidget);
      await emit(tester, networkError);
      await tester.pump(const Duration(seconds: 2));
      await tester.pumpAndSettle();
      expect(stops, 0);
      await finish(tester, 2);
    });
  }

  Future<void> openMenuItem(WidgetTester tester, String item) async {
    await tester.tap(find.byTooltip('Импорт и экспорт'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text(item));
    await tester.pumpAndSettle();
    await tester.tap(find.text(item));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 450));
    await tester.pump();
  }

  for (final item in ['Копировать JSON', 'Добавить подписку']) {
    testWidgets('cancelling $item does not disarm the active tunnel',
        (tester) async {
      startResult = connected;
      await launch(tester);
      await openMenuItem(tester, item);
      await tester.tap(find.text('Отмена'));
      await tester.pumpAndSettle();
      expect(copies + stops + writes, 0);
      expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
      await emit(tester, networkError);
      expect(find.textContaining('Повторная попытка 1/3'), findsOneWidget);
      await tester.pump(const Duration(seconds: 2));
      await finish(tester, 2);
    });
  }

  for (final background in [true, false]) {
    testWidgets('a JSON export confirmation is scoped to the current visit (left $background)',
        (tester) async {
      startResult = connected;
      await launch(tester);
      await openMenuItem(tester, 'Копировать JSON');
      if (background) {
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
        await tester.pump();
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
        await tester.pump();
      }
      await tester.tap(find.text('Продолжить'));
      await tester.pumpAndSettle();
      expect(copies, background ? 0 : 1);
      expect(stops + writes, 0);
      expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
      await finish(tester, 1);
    });
  }

  for (final interrupted in [networkError, revoked, disconnected]) {
    testWidgets('export leaves recovery up to the latest VPN state: ${interrupted["message"] ?? "stop"}',
        (tester) async {
      startResult = connected;
      await launch(tester);
      await openMenuItem(tester, 'Копировать JSON');
      await emit(tester, interrupted);
      await tester.pump(const Duration(seconds: 5));
      expect(starts, 1, reason: 'Do not restart behind an open export dialog');
      await tester.tap(find.text('Отмена'));
      await tester.pumpAndSettle();
      expect(copies + stops + writes, 0);
      await tester.pump(const Duration(seconds: 3));
      await finish(tester, interrupted == networkError ? 2 : 1);
    });
  }

  for (final lateError in [false, true]) {
    testWidgets('cancel outstanding permission and ignore late response (error $lateError)',
        (tester) async {
      final consent = permissionResult = Completer<bool>();
      await launch(tester, awaitingConsent: true);
      expect(find.text('ОЖИДАНИЕ РАЗРЕШЕНИЯ VPN'), findsOneWidget);
      await tester.tap(find.text('Отменить запуск'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.byIcon(Icons.power_settings_new_rounded), findsOneWidget);
      expect(find.text('Отменить запуск'), findsNothing);
      if (lateError) {
        consent.completeError(PlatformException(code: 'permission_failed'));
      } else {
        consent.complete(true);
      }
      await tester.pumpAndSettle();
      expect(stops + writes, 0);
      await finish(tester, 0);
    });
  }

  testWidgets('an expired permission request cannot start after return from Android',
      (tester) async {
    final consent = permissionResult = Completer<bool>();
    await launch(tester, awaitingConsent: true);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    await tester.pump(const Duration(seconds: 61));
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    expect(find.byIcon(Icons.power_settings_new_rounded), findsOneWidget);
    consent.complete(true);
    await tester.pumpAndSettle();
    expect(find.textContaining('Время ожидания разрешения истекло'), findsOneWidget);
    await finish(tester, 0);
  });

  testWidgets('late consent for a cancelled intent cannot authorize its replacement',
      (tester) async {
    final old = permissionResult = Completer<bool>();
    await launch(tester, awaitingConsent: true);
    await tester.tap(find.text('Отменить запуск'));
    await tester.pumpAndSettle();
    final next = permissionResult = Completer<bool>();
    await tester.tap(find.byIcon(Icons.power_settings_new_rounded));
    await tester.pump();
    await tester.runAsync(() => Future<void>.delayed(Duration.zero));
    await tester.pump(const Duration(milliseconds: 350));
    expect(permissions, 2);
    old.complete(true);
    await tester.pump();
    expect(starts, 0);
    expect(find.text('Отменить запуск'), findsOneWidget);
    next.complete(false);
    await tester.pumpAndSettle();
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('native revocation releases a pending consent prompt immediately',
      (tester) async {
    final consent = permissionResult = Completer<bool>();
    await launch(tester, awaitingConsent: true);
    await emit(tester, revoked);
    await tester.pump(const Duration(milliseconds: 350));
    expect(find.byIcon(Icons.power_settings_new_rounded), findsOneWidget);
    expect(find.text('ОШИБКА ПОДКЛЮЧЕНИЯ'), findsOneWidget);
    consent.complete(true);
    await finish(tester, 0);
  });

  testWidgets('missing start acknowledgement with unknown status never invites a second start',
      (tester) async {
    final consent = permissionResult = Completer<bool>();
    final ack = startAck = Completer<void>();
    await launch(tester, awaitingConsent: true);
    consent.complete(true);
    await tester.pump();
    expect(starts, 1);
    final read = pending = Completer<Map<String, String>>();
    await tester.pump(const Duration(seconds: 13));
    await tester.pump();
    expect(pending, isNull);
    expect(find.text('СТАТУС VPN НЕ ПОДТВЕРЖДЁН'), findsOneWidget);
    await tester.tap(find.byIcon(Icons.power_settings_new_rounded));
    await tester.pump();
    expect(starts, 1);
    await emit(tester, connected);
    read.complete(disconnected);
    ack.completeError(PlatformException(code: 'start_failed'));
    await tester.pumpAndSettle();
    expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
    await finish(tester, 1);
  });

  for (final event in [connected, revoked]) {
    testWidgets('a lost start reply cannot mask a newer ${event["state"]} event',
        (tester) async {
      final consent = permissionResult = Completer<bool>();
      final ack = startAck = Completer<void>();
      await launch(tester, awaitingConsent: true);
      consent.complete(true);
      await tester.pump();
      await emit(tester, event);
      await tester.pump(const Duration(seconds: 13));
      await tester.pump();
      expect(find.byIcon(Icons.power_settings_new_rounded), findsOneWidget);
      expect(find.text(event == connected ? 'VPN ПОДКЛЮЧЁН' : 'ОШИБКА ПОДКЛЮЧЕНИЯ'),
          findsOneWidget);
      if (event == connected) {
        await tester.tap(find.byIcon(Icons.power_settings_new_rounded));
        await tester.pumpAndSettle();
        expect(stops, 1);
      }
      ack.complete();
      await tester.pumpAndSettle();
      expect(find.text(event == connected ? 'VPN ОТКЛЮЧЁН' : 'ОШИБКА ПОДКЛЮЧЕНИЯ'),
          findsOneWidget);
      await finish(tester, 1);
    });
  }

  testWidgets('standard disconnect disarms subsequent network errors',
      (tester) async {
    startResult = connected;
    await launch(tester);
    await tester.tap(find.byIcon(Icons.power_settings_new_rounded));
    await tester.pumpAndSettle();
    expect(find.text('VPN ОТКЛЮЧЁН'), findsOneWidget);
    await emit(tester, networkError);
    await finish(tester, 1);
  });

  testWidgets('retries are opt-in', (tester) async {
    enabled = false;
    await launch(tester);
    await emit(tester, networkError);
    await finish(tester, 1);
  });
}
