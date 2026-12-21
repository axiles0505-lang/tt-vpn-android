// The OS picker and decryption bridge are test doubles. CI separately exercises
// Android's document picker, actual encryption and a clean device restore.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:file_selector_platform_interface/file_selector_platform_interface.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/main.dart';
import 'package:tt_vpn/portable_backup.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/saved_subscription.dart';
import 'package:tt_vpn/subscription_batch.dart';
import 'package:tt_vpn/subscription_catalog.dart';

class _Picker extends FileSelectorPlatform {
  @override
  Future<XFile?> openFile({
    List<XTypeGroup>? acceptedTypeGroups,
    String? initialDirectory,
    String? confirmButtonText,
  }) async => XFile.fromData(
    Uint8List.fromList([...ascii.encode('TTVPN01\n'), ...List.filled(60, 0)]),
    name: 'synthetic.ttvpn',
  );
}

enum _Case {
  confirm,
  cancel,
  storageError,
  timeout,
  resumed,
  repeated,
  starsOnly,
  conflict,
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const native = MethodChannel('dev.idy.sing_box_flutter/methods');
  const events = MethodChannel('dev.idy.sing_box_flutter/events');
  const bridge = MethodChannel('com.ttvpn.platform/widget');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final fixture = File('../compatibility/profiles-0.14.3.json')
      .readAsStringSync();

  for (final outcome in <String, String>{
    'verified': 'Зашифрованная копия сохранена и проверена',
    'export_mismatch': 'Содержимое файла не совпало',
    'export_unverified': 'Не удалось проверить файл',
    'export_failed': 'Не удалось записать файл',
    'cancelled': '',
  }.entries) {
    testWidgets('save backup with a 0.14.3 library: ${outcome.key}', (
      tester,
    ) async {
      const success = 'Зашифрованная копия сохранена и проверена';
      var attempts = 0, writes = 0;
      final envelope = Uint8List.fromList([
        ...ascii.encode('TTVPN01\n'),
        ...List.filled(64, 0),
      ]);
      messenger.setMockMethodCallHandler(events, (_) async => null);
      messenger.setMockMethodCallHandler(native, (call) async {
        if (call.method == 'getVersion') return 'fixture';
        if (call.method == 'getStatus') return {'state': 'disconnected'};
        if (call.method == 'start') writes++;
        return null;
      });
      messenger.setMockMethodCallHandler(bridge, (call) async {
        switch (call.method) {
          case 'loadProfiles':
            return fixture;
          case 'listApps':
            return [];
          case 'vpnProtectionStatus':
            return <String, bool?>{};
          case 'saveProfiles':
            writes++;
            return true;
          case 'sealBackup':
            return envelope;
          case 'exportBackup':
            attempts++;
            final args = call.arguments as Map;
            expect(args.keys.toSet(), {'name', 'data'});
            expect(args['name'], 'TT-VPN.ttvpn');
            expect(args['data'], envelope);
            if (outcome.key == 'verified') return true;
            if (outcome.key == 'cancelled') return false;
            throw PlatformException(
              code: outcome.key,
              message: 'private-provider-details',
            );
          default:
            return true;
        }
      });
      addTearDown(() {
        for (final channel in [native, events, bridge]) {
          messenger.setMockMethodCallHandler(channel, null);
        }
      });
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      tester.view.physicalSize = const Size(412, 918);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(const TTApp());
      await tester.pumpAndSettle();
      await tester.tap(find.byIcon(Icons.tune).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Создать'));
      // The busy indicator keeps animating while the password form is open.
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 450));
      await tester.pump();
      final fields = find.byType(TextFormField);
      expect(fields, findsNWidgets(2));
      for (final field in [fields.first, fields.last]) {
        await tester.enterText(field, 'only-test-fixture');
      }
      await tester.tap(find.text('Продолжить'));
      await tester.pumpAndSettle();
      expect(attempts, 1);
      expect(writes, 0);
      expect(find.textContaining('private-provider-details'), findsNothing);
      if (outcome.value.isNotEmpty) {
        expect(find.textContaining(outcome.value), findsWidgets);
      }
      if (outcome.key != 'verified')
        expect(find.textContaining(success), findsNothing);
      if (outcome.key == 'cancelled')
        expect(find.byType(SnackBar), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  for (final scenario in _Case.values) {
    testWidgets('merge protected backup into 0.14.3: ${scenario.name}', (
      tester,
    ) async {
      final original = jsonDecode(fixture);
      final local = ProfileLibrary()..restore(original['library']);
      final localSources = SubscriptionCatalog()
        ..restore(original['subscriptions'], local);
      final remote = ProfileLibrary();
      final same = remote.add('Incoming name', local.selected!.config);
      final duplicate = scenario == _Case.repeated;
      if (!duplicate) remote.toggleFavorite(same);
      final incoming = SubscriptionCatalog()
        ..put(
          localSources.sources.first.withAutoRefresh(true),
          members: [same],
        );
      final starsOnly = scenario == _Case.starsOnly;
      if (!duplicate && !starsOnly) {
        final extra = remote.add(
          'Delta',
          parseSubscriptionBatch('hy2://synthetic@delta.invalid:443#Delta')
              .profiles
              .single
              .config,
        );
        incoming.put(
          SavedSubscription(
            Uri.parse('https://unit.invalid/extra'),
            autoRefresh: true,
          ),
          members: [same, extra],
        );
      }
      var stored = fixture;
      var writes = 0, checks = 0, starts = 0, opens = 0;
      final delayedCheck = Completer<void>();
      final protection = <bool>[];
      final previous = FileSelectorPlatform.instance;
      FileSelectorPlatform.instance = _Picker();
      messenger.setMockMethodCallHandler(events, (_) async => null);
      messenger.setMockMethodCallHandler(native, (call) async {
        if (call.method == 'getVersion') return 'synthetic';
        if (call.method == 'getStatus') return {'state': 'disconnected'};
        if (call.method == 'checkConfig') {
          checks++;
          if (scenario == _Case.timeout || scenario == _Case.resumed) {
            await delayedCheck.future;
          }
        }
        if (['start', 'stop', 'requestPermission'].contains(call.method))
          starts++;
        return null;
      });
      Object? bridgeResult(MethodCall call) {
        switch (call.method) {
          case 'loadProfiles':
            return stored;
          case 'listApps':
            return [
              {'package': 'example.app.synthetic', 'label': 'Demo'},
            ];
          case 'protectScreen':
            protection.add(call.arguments as bool);
            return true;
          case 'openBackup':
            opens++;
            return backupPayload(remote, incoming);
          case 'saveProfiles':
            writes++;
            if (scenario == _Case.storageError) return false;
            stored = call.arguments as String;
            return true;
          case 'vpnProtectionStatus':
            return <String, bool?>{};
          default:
            return true;
        }
      }

      // Android Flutter replies arrive as unmodifiable ByteData. The usual
      // mock method handler produces writable envelopes and hides this case.
      messenger.setMockMessageHandler(bridge.name, (message) async {
        final call = bridge.codec.decodeMethodCall(message);
        final data = bridge.codec.encodeSuccessEnvelope(bridgeResult(call));
        return data.asUnmodifiableView();
      });
      addTearDown(() {
        FileSelectorPlatform.instance = previous;
        for (final channel in [native, events, bridge]) {
          messenger.setMockMethodCallHandler(channel, null);
        }
      });
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      tester.view.physicalSize = const Size(412, 918);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(const TTApp());
      await tester.pumpAndSettle();
      await tester.tap(find.byIcon(Icons.tune).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Восстановить'));
      Future<void> animate() async {
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 450));
        await tester.pump();
      }

      await animate();
      await tester.enterText(find.byType(TextFormField), 'only-test-fixture');
      await tester.tap(find.text('Продолжить'));
      await animate();
      await animate();
      expect(opens, 1);
      expect(protection, [true, false]);
      expect(writes, 0);
      expect(stored == fixture, isTrue);
      if (scenario == _Case.timeout || scenario == _Case.resumed) {
        expect(checks, 1);
        if (scenario == _Case.timeout) {
          await tester.pump(const Duration(seconds: 6));
          expect(
            find.textContaining('Проверка заняла слишком много времени'),
            findsWidgets,
          );
        } else {
          tester.binding.handleAppLifecycleStateChanged(
            AppLifecycleState.paused,
          );
          tester.binding.handleAppLifecycleStateChanged(
            AppLifecycleState.resumed,
          );
        }
        delayedCheck.complete();
        await tester.pumpAndSettle();
        expect(checks, 1);
      } else if (duplicate) {
        expect(
          find.textContaining('Все данные копии уже сохранены'),
          findsWidgets,
        );
      } else {
        expect(find.text('Восстановить копию?'), findsOneWidget);
        expect(
          find.textContaining('Новых отметок в избранном — 1'),
          findsOneWidget,
        );
        expect(find.textContaining('Уже в библиотеке — 1'), findsOneWidget);
        if (scenario == _Case.conflict) {
          await messenger.handlePlatformMessage(
            events.name,
            events.codec.encodeSuccessEnvelope({
              'type': 'status',
              'state': 'disconnected',
            }),
            null,
          );
          await tester.pump();
        }
        final button = find.widgetWithText(
          scenario == _Case.cancel ? TextButton : FilledButton,
          scenario == _Case.cancel ? 'Отмена' : 'Восстановить',
        );
        await tester.tap(button);
        await tester.pumpAndSettle();
      }
      expect(find.text('Восстановить копию?'), findsNothing);
      final saved = scenario == _Case.confirm || starsOnly;
      expect(writes, saved || scenario == _Case.storageError ? 1 : 0);
      if (saved) {
        final data = jsonDecode(stored);
        final library = ProfileLibrary()..restore(data['library']);
        final groups = SubscriptionCatalog()
          ..restore(data['subscriptions'], library);
        expect(library.items.length, starsOnly ? 3 : 4);
        expect(library.selected!.config == local.selected!.config, isTrue);
        expect(library.selected!.label, 'Demo beta');
        expect(library.items.where(library.isFavorite).length, 3);
        expect(groups.sources.length, starsOnly ? 2 : 3);
        expect(groups.sources.every((s) => !s.autoRefresh), isTrue);
        expect(
          groups.members(groups.sources.first, library).map((p) => p.label),
          ['Demo alpha', 'Demo beta'],
        );
        if (!starsOnly) {
          expect(
            groups.members(groups.sources.last, library).map((p) => p.label),
            ['Demo beta', 'Delta'],
          );
        }
        expect(data['appRouting'], original['appRouting']);
        expect(stored.contains('only-test-fixture'), isFalse);
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpWidget(const TTApp());
        await tester.pumpAndSettle();
        expect(find.text('Demo beta'), findsOneWidget);
        expect(find.byTooltip('Убрать из избранного'), findsOneWidget);
      } else {
        expect(stored == fixture, isTrue);
      }
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }
}
