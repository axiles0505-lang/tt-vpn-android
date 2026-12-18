// Real settings callbacks with a synthetic Android bridge. No tunnel is opened.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/app_routing.dart';
import 'package:tt_vpn/app_routing_page.dart';
import 'package:tt_vpn/extra_network.dart';
import 'package:tt_vpn/extra_network_page.dart';
import 'package:tt_vpn/main.dart';
import 'package:tt_vpn/network_options.dart';
import 'package:tt_vpn/network_options_page.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/subscription_batch.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const native = MethodChannel('dev.idy.sing_box_flutter/methods');
  const events = MethodChannel('dev.idy.sing_box_flutter/events');
  const bridge = MethodChannel('com.ttvpn.platform/widget');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  const package = 'org.example.private';
  const rule =
      CustomRule(RouteMatch.domain, RouteAction.block, 'blocked.invalid');
  late String saved, original;
  late bool pause, accept, valid;
  late int writes, starts;
  final widgets = <String?>[];
  final checked = <String>[];
  Completer<void>? validation;
  Completer<bool>? storage;
  Completer<Map<String, String>>? pending;

  setUp(() {
    final lib = ProfileLibrary();
    final demo = lib.add(
        'Local demo',
        parseSubscriptionBatch('hy2://synthetic@demo.invalid:443')
            .profiles
            .single
            .config);
    lib.toggleFavorite(demo);
    saved = original = jsonEncode({
      'library': lib.snapshot(),
      'autoProbe': false,
      'advanced': true,
      'networkOptions': const NetworkOptions(mtu: 1280).toJson(),
      'extraNetwork': const ExtraNetwork().toJson(),
      'appRouting': {
        'mode': 'selected',
        'packages': [package]
      },
    });
    pause = accept = valid = true;
    writes = starts = 0;
    validation = null;
    storage = null;
    pending = null;
    widgets.clear();
    checked.clear();
    messenger.setMockMethodCallHandler(events, (_) async => null);
    messenger.setMockMethodCallHandler(native, (call) async {
      switch (call.method) {
        case 'getVersion':
          return 'synthetic';
        case 'getStatus':
          final read = pending;
          pending = null;
          if (read != null) return read.future;
          return {'state': 'disconnected'};
        case 'checkConfig':
          checked.add(call.arguments['config'] as String);
          if (validation != null) await validation!.future;
          if (!valid) throw PlatformException(code: 'invalid');
        case 'start':
        case 'requestPermission':
          starts++;
      }
      return null;
    });
    messenger.setMockMethodCallHandler(bridge, (call) async {
      switch (call.method) {
        case 'loadProfiles':
          return saved;
        case 'listApps':
          return [
            {'package': package, 'label': 'Private reader'}
          ];
        case 'selectProfile':
          widgets.add(call.arguments as String?);
          return call.arguments != null || pause;
        case 'saveProfiles':
          writes++;
          if (writes == 1 && storage != null && !await storage!.future)
            return false;
          if (!accept) return false;
          saved = call.arguments as String;
          return true;
        case 'vpnProtectionStatus':
          return <String, bool?>{};
      }
      return null;
    });
  });

  tearDown(() {
    for (final channel in [native, events, bridge]) {
      messenger.setMockMethodCallHandler(channel, null);
    }
  });

  Future<void> start(WidgetTester tester) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    tester.view.physicalSize = const Size(420, 1200);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(const TTApp());
    await tester.pumpAndSettle();
    expect(widgets.last, contains(package));
    widgets.clear();
  }

  Future<void> setting(WidgetTester tester, String title) async {
    final target = find.text(title);
    if (target.evaluate().isEmpty) {
      await tester.scrollUntilVisible(
          target, title.startsWith('Компактный') ? -380 : 380,
          scrollable: find.byType(Scrollable).first);
    }
    await tester.ensureVisible(target);
    await tester.pump(const Duration(milliseconds: 350));
    await tester.tap(target);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 450));
  }

  Future<void> edit(WidgetTester tester, String kind) async {
    await tester
        .tap(find.byIcon(kind == 'apps' ? Icons.apps : Icons.tune).last);
    await tester.pumpAndSettle();
    switch (kind) {
      case 'apps':
        final page = tester.widget<AppRoutingPage>(find.byType(AppRoutingPage));
        expect(page.editable, isTrue);
        page.onSave!(AppRoutingChoice(AppRoutingMode.all, {}));
      case 'mtu':
        await setting(tester, 'DNS · MTU · QUIC');
        Navigator.of(tester.element(find.byType(NetworkOptionsPage)))
            .pop(const NetworkOptions(mtu: 1400));
      case 'rule':
        await setting(tester, 'Proxy / Direct / Block · Inbounds');
        Navigator.of(tester.element(find.byType(ExtraNetworkPage)))
            .pop(const ExtraNetwork(rules: [rule]));
    }
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 450));
  }

  Future<void> saveAppearance(WidgetTester tester) async {
    if (tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex != 3) {
      await tester.tap(find.byIcon(Icons.tune).last);
    }
    await tester.pump(const Duration(milliseconds: 450));
    await setting(tester, 'Компактный главный экран');
  }

  void verifyStored(String? changed) {
    final data = jsonDecode(saved);
    expect(data['library'] == null, isFalse);
    expect(data['library'], jsonDecode(original)['library']);
    expect(data['networkOptions']['mtu'], changed == 'mtu' ? 1400 : 1280);
    expect(data['extraNetwork']['rules'],
        changed == 'rule' ? [rule.toJson()] : []);
    expect(data['appRouting']['mode'], changed == 'apps' ? 'all' : 'selected');
    expect(data['appRouting']['packages'], changed == 'apps' ? [] : [package]);
    expect(starts, 0);
  }

  for (final kind in ['mtu', 'rule', 'apps']) {
    testWidgets(
        '$kind validates the exact widget configuration before committing',
        (tester) async {
      await start(tester);
      await edit(tester, kind);
      await tester.pumpAndSettle();
      expect(checked, hasLength(1));
      expect(writes, 1);
      expect(widgets, [null, checked.single]);
      verifyStored(kind);
      await tester.pumpWidget(const SizedBox.shrink());
    });

    testWidgets('$kind cannot enter the next save after storage refusal',
        (tester) async {
      await start(tester);
      accept = false;
      await edit(tester, kind);
      await tester.pumpAndSettle();
      expect(writes, 1);
      expect(saved == original, isTrue);
      expect(widgets.last, contains(package));
      accept = true;
      await saveAppearance(tester);
      expect(jsonDecode(saved)['compact'], isTrue);
      verifyStored(null);
      await tester.pumpWidget(const SizedBox.shrink());
    });

    testWidgets('$kind discards a late idle snapshot after a connected event',
        (tester) async {
      await start(tester);
      final read = pending = Completer<Map<String, String>>();
      await edit(tester, kind);
      expect(pending, isNull);
      await messenger.handlePlatformMessage(
          events.name,
          events.codec
              .encodeSuccessEnvelope({'type': 'status', 'state': 'connected'}),
          null);
      await tester.pump();
      read.complete({'state': 'disconnected'});
      await tester.pumpAndSettle();
      expect(writes, 0);
      await tester.tap(find.byIcon(Icons.power_settings_new).last);
      await tester.pumpAndSettle();
      expect(find.text('VPN ПОДКЛЮЧЁН'), findsOneWidget);
      verifyStored(null);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  for (final ok in [true, false]) {
    testWidgets('a preference change waits for a pending rule write ($ok)',
        (tester) async {
      await start(tester);
      storage = Completer<bool>();
      await edit(tester, 'rule');
      await saveAppearance(tester);
      expect(writes, 1);
      storage!.complete(ok);
      await tester.pumpAndSettle();
      expect(writes, 2);
      expect(jsonDecode(saved)['compact'], isTrue);
      verifyStored(ok ? 'rule' : null);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets(
      'a draft cannot escape through a preference write while checking the core',
      (tester) async {
    await start(tester);
    validation = Completer<void>();
    await edit(tester, 'mtu');
    await saveAppearance(tester);
    expect(writes, 1);
    verifyStored(null);
    valid = false;
    validation!.complete();
    await tester.pumpAndSettle();
    expect(writes, 1);
    verifyStored(null);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final timeout in [true, false]) {
    testWidgets(
        'a late successful check cannot commit after '
        '${timeout ? "timeout" : "leaving and returning"}', (tester) async {
      await start(tester);
      validation = Completer<void>();
      await edit(tester, 'rule');
      expect(checked, hasLength(1));
      if (timeout) {
        await tester.pump(const Duration(seconds: 6));
      } else {
        tester.binding
            .handleAppLifecycleStateChanged(AppLifecycleState.inactive);
        await tester.pump();
        tester.binding
            .handleAppLifecycleStateChanged(AppLifecycleState.resumed);
        await tester.pump();
      }
      validation!.complete();
      await tester.pumpAndSettle();
      expect(writes, 0);
      expect(widgets, isNot(contains(null)));
      expect(widgets.last, contains(package));
      await saveAppearance(tester);
      expect(writes, 1);
      verifyStored(null);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('widget refusal prevents changing app routing', (tester) async {
    await start(tester);
    pause = false;
    await edit(tester, 'apps');
    await tester.pumpAndSettle();
    expect(writes, 0);
    expect(widgets.last, contains(package));
    verifyStored(null);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
