// From platform/client run flutter test ../compatibility/profile_upgrade_test.dart.
// The frozen JSON was serialized with e15639f (0.14.3+35). Only .invalid
// peers and synthetic source metadata. Never regenerate with today's models.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/main.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const native = MethodChannel('dev.idy.sing_box_flutter/methods');
  const events = MethodChannel('dev.idy.sing_box_flutter/events');
  const bridge = MethodChannel('com.ttvpn.platform/widget');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final fixture = File('../compatibility/profiles-0.14.3.json')
      .readAsStringSync();

  for (final (origin, single, damaged) in [
    ('0.14.3 overlapping sources', false, false),
    ('legacy single source', true, false),
    ('0.14.3 after retrying damaged network options', false, true),
  ]) {
    testWidgets('$origin survives first save and cold read', (tester) async {
      final original = jsonDecode(fixture) as Map<String, dynamic>;
      if (single) {
        final sources = original.remove('subscriptions') as List;
        original['savedSubscription'] = sources.first['source'];
      }
      var store = jsonEncode(original);
      var writes = 0;
      var starts = 0;
      var reads = 0;
      String? widgetProfile;
      var staged = 0;
      messenger.setMockMethodCallHandler(events, (_) async => null);
      messenger.setMockMethodCallHandler(native, (call) async {
        if (call.method == 'getVersion') return 'synthetic';
        if (call.method == 'getStatus') return {'state': 'disconnected'};
        if (call.method == 'start') starts++;
        return null;
      });
      messenger.setMockMethodCallHandler(bridge, (call) async {
        switch (call.method) {
          case 'loadProfiles':
            reads++;
            return store;
          case 'saveProfiles':
            writes++;
            store = call.arguments as String;
            return true;
          case 'selectProfile':
            widgetProfile = call.arguments as String?;
            if (widgetProfile != null) staged++;
            return true;
          case 'listApps':
            return [
              {'package': 'example.app.synthetic', 'label': 'Demo'},
            ];
          case 'vpnProtectionStatus':
            return <String, bool?>{};
          default:
            return true;
        }
      });
      addTearDown(() {
        for (final channel in [native, events, bridge]) {
          messenger.setMockMethodCallHandler(channel, null);
        }
      });
      tester.view.physicalSize = const Size(400, 820);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      Future<void> boot({bool retry = false}) async {
        widgetProfile = null;
        final clean = store;
        if (retry) {
          final broken = jsonDecode(clean);
          // Not selectable by the old UI. Simulate damaged storage.
          broken['networkOptions']['mtu'] = 1390;
          store = jsonEncode(broken);
        }
        final beforeRead = store;
        await tester.pumpWidget(const TTApp());
        await tester.pumpAndSettle();
        if (retry) {
          expect(find.text('Demo beta'), findsNothing);
          expect(find.text('Первое подключение'), findsNothing);
          expect(staged, 0);
          expect(writes, 0);
          expect(starts, 0);
          expect(store, beforeRead);
          store = clean;
          await tester.tap(find.text('Прочитать снова'));
          await tester.pumpAndSettle();
        }
        expect(find.text('Demo beta'), findsOneWidget);
        expect(find.text('Demo alpha'), findsOneWidget);
        expect(find.text('Demo gamma'), findsOneWidget);
        expect(widgetProfile, isNotNull);
        final active = jsonDecode(widgetProfile!);
        expect(active['outbounds'][0]['server'], 'beta.invalid');
        expect(
          active['inbounds'][0]['include_package'],
          contains('example.app.synthetic'),
        );
        expect(active['inbounds'][0]['mtu'], 1360);
        expect(starts, 0);
      }

      await boot(retry: damaged);
      expect(writes, 0);
      expect(jsonDecode(store), original);
      await tester.tap(find.byIcon(Icons.tune).last);
      await tester.pumpAndSettle();
      final toggle = find.text('Компактный главный экран');
      await tester.ensureVisible(toggle);
      await tester.pumpAndSettle();
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      final expected = {
        ...original,
        'compact': true,
        'autoProbe': false,
        'autoProbePolicy': 3,
      };
      if (single) {
        // Old snapshots have no membership. Do not assign arbitrary servers.
        expected['subscriptions'] = [
          {'source': expected.remove('savedSubscription'), 'members': []},
        ];
      }
      expect(writes, 1);
      expect(jsonDecode(store), expected);
      await tester.pumpWidget(const SizedBox.shrink());
      await boot();
      expect(reads, damaged ? 3 : 2);
      expect(writes, 1);
      expect(jsonDecode(store), expected);
      await tester.tap(find.byIcon(Icons.layers_outlined).last);
      await tester.pumpAndSettle();
      expect(
        find.text(single ? 'Подписки · 1' : 'Подписки · 2'),
        findsOneWidget,
      );
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }
}
