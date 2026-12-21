// Test the exact file distributed with the Android preview. The picker, engine
// and encrypted storage are doubles. No network request or VPN is needed.
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' show SemanticsAction;

import 'package:file_selector_platform_interface/file_selector_platform_interface.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show RenderParagraph;
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/main.dart';
import 'package:tt_vpn/profile_export.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/profile_safety.dart';

const name = 'TT-VPN-Demo-Servers.json';
const labels = ['TT Demo · Нидерланды', 'TT Demo · Германия'];

class _Picker extends FileSelectorPlatform {
  _Picker(this.data);
  final Uint8List data;
  int requests = 0;

  @override
  Future<XFile?> openFile({
    List<XTypeGroup>? acceptedTypeGroups,
    String? initialDirectory,
    String? confirmButtonText,
  }) async {
    expect(acceptedTypeGroups!.single.extensions, contains('json'));
    requests++;
    return XFile.fromData(data, name: name, mimeType: 'application/json');
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final bytes = File('../compatibility/$name').readAsBytesSync();
  test(
    'offline sample round-trips with two reserved hosts and local DNS only',
    () {
      final raw = utf8.decode(bytes).trim();
      final batch = decodeLibraryExport(raw)!;
      expect(batch.profiles.map((p) => p.label), labels);
      final library = ProfileLibrary();
      for (final (index, item) in batch.profiles.indexed) {
        checkProfileSafety(item.config);
        final config = jsonDecode(item.config);
        final outbound = config['outbounds'].single;
        expect(outbound['type'], 'hysteria2');
        expect(outbound['server'], ['ams.invalid', 'fra.invalid'][index]);
        expect(outbound['tls']['server_name'], outbound['server']);
        expect(outbound['password'] == 'synthetic', isTrue);
        expect(config['dns']['servers'].single['server'], '127.0.0.1');
        expect(config['dns']['servers'].single['type'], 'udp');
        expect(config['route']['final'], outbound['tag']);
        library.add(item.label, item.config);
      }
      expect(encodeLibraryExport(library.items) == raw, isTrue);
    },
  );

  const appId = String.fromEnvironment('TT_APP_ID');
  for (final (offline, legacy, accessible) in [
    (false, false, false), (false, true, false),
    if (appId.isNotEmpty) ...[
      (true, false, false), (true, true, false), (true, false, true),
    ],
  ]) {
    testWidgets(
      'preview, cancel, storage error and retry (legacy $legacy, built-in $offline, large text $accessible)',
      (tester) async {
        const native = MethodChannel('dev.idy.sing_box_flutter/methods');
        const events = MethodChannel('dev.idy.sing_box_flutter/events');
        const bridge = MethodChannel('com.ttvpn.platform/widget');
        final messenger =
            TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
        final picker = _Picker(bytes);
        final previous = FileSelectorPlatform.instance;
        FileSelectorPlatform.instance = picker;
        final initial = legacy
            ? File('../compatibility/profiles-0.14.3.json').readAsStringSync()
            : null;
        var saved = initial;
        int starts = 0, writes = 0, widgetConfigs = 0;
        final exported = <bool>[];
        var damaged = false;
        messenger.setMockMethodCallHandler(events, (_) async => null);
        messenger.setMockMethodCallHandler(native, (call) async {
          if (call.method == 'getVersion') return 'fixture';
          if (call.method == 'getStatus') return {'state': 'disconnected'};
          if (call.method == 'start' || call.method == 'requestPermission')
            starts++;
          return null;
        });
        messenger.setMockMethodCallHandler(bridge, (call) async {
          if (call.method == 'loadProfiles') return saved;
          if (call.method == 'exportJson') {
            final args = call.arguments as Map;
            exported.add(args['name'] == 'tt-vpn-servers.json' &&
                args['data'] == utf8.decode(bytes).trim());
            if (damaged) throw PlatformException(code: 'export_mismatch', message: 'provider-private');
            return true;
          }
          if (call.method == 'selectProfile' && call.arguments != null) widgetConfigs++;
          if (call.method == 'saveProfiles') {
            if (++writes == 1) return false;
            saved = call.arguments as String;
          }
          if (call.method == 'listApps')
            return [
              {'package': 'example.app.synthetic', 'label': 'Demo'},
            ];
          if (call.method == 'vpnProtectionStatus') return <String, bool?>{};
          return true;
        });
        addTearDown(() {
          FileSelectorPlatform.instance = previous;
          for (final channel in [native, events, bridge]) {
            messenger.setMockMethodCallHandler(channel, null);
          }
        });
        tester.binding.handleAppLifecycleStateChanged(
          AppLifecycleState.resumed,
        );
        if (accessible) {
          tester.platformDispatcher.textScaleFactorTestValue = 2.0;
          addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        }
        tester.view.physicalSize = accessible ? const Size(320, 740) : const Size(400, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        await tester.pumpWidget(const TTApp());
        await tester.pumpAndSettle();
        for (final step in ['cancel', 'denied', 'accept', 'duplicate']) {
          if (offline) {
            // Let the storage error toast leave the last row unobstructed.
            await tester.pump(const Duration(seconds: 5));
            await tester.pumpAndSettle();
            if (accessible && step == 'cancel') {
              await tester.ensureVisible(find.text('Добавить подписку'));
              await tester.pumpAndSettle();
              tester.semantics.tap(find.semantics.byLabel('Добавить подписку'));
              await tester.pumpAndSettle();
            } else if (step == 'cancel' || step == 'duplicate') {
              await tester.tap(find.byIcon(Icons.layers_outlined).last);
              await tester.pumpAndSettle();
            }
            final demo = find.text('Демосерверы без кода');
            await tester.ensureVisible(demo);
            await tester.pumpAndSettle();
            if (accessible) {
              tester.semantics.tap(find.semantics.byLabel(RegExp('Демосерверы без кода')));
            } else {
              await tester.tap(demo);
            }
          } else {
            await tester.tap(find.byTooltip('Импорт и экспорт'));
            await tester.pumpAndSettle();
            await tester.tap(find.text('Импорт файла'));
          }
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 450));
          if (step != 'duplicate') {
            final dialog = find.byType(AlertDialog);
            for (final label in labels) {
              expect(
                find.descendant(of: dialog, matching: find.text(label)),
                findsOneWidget,
              );
            }
            expect(saved == initial, isTrue);
            final action = step == 'cancel' ? 'Отмена' : 'Добавить';
            if (accessible) {
              tester.semantics.tap(find.semantics.byLabel(action));
            } else {
              await tester.tap(find.descendant(of: dialog, matching: find.text(action)));
            }
          }
          await tester.pumpAndSettle();
          if (step == 'cancel' || step == 'denied') {
            expect(saved == initial, isTrue);
            expect(writes, step == 'cancel' ? 0 : 1);
            expect(find.text(labels.first), findsNothing);
          }
        }
        expect(picker.requests, offline ? 0 : 4);
        expect(writes, 2);
        final data = jsonDecode(saved!);
        final items = data['library']['items'] as List;
        expect(items.length, legacy ? 5 : 2);
        expect(items.skip(items.length - 2).map((v) => v['label']), labels);
        final distributed = decodeLibraryExport(utf8.decode(bytes).trim())!;
        expect(items.skip(items.length - 2).map((v) => v['config']).join() ==
            distributed.profiles.map((p) => p.config).join(), isTrue);
        if (initial != null) {
          final original = jsonDecode(initial);
          expect(data['subscriptions'], original['subscriptions']);
          expect(items.take(3).toList(), original['library']['items']);
          expect(data['library']['selected'], original['library']['selected']);
        } else {
          expect(data['subscriptions'], isEmpty);
        }
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpWidget(const TTApp());
        await tester.pumpAndSettle();
        expect(find.text(legacy ? 'Demo beta' : labels.first), findsOneWidget);
        if (!legacy) {
          expect(find.text('Демо без подключения'), findsOneWidget);
          if (accessible) {
            final power = find.semantics.byLabel('Подключиться');
            expect(power.evaluate().single.getSemanticsData().hasAction(SemanticsAction.tap), isFalse);
          }
          await tester.tap(find.byIcon(Icons.power_settings_new_rounded));
          await tester.pumpAndSettle();
          expect(widgetConfigs, 0);
          if (offline) {
            final before = saved;
            for (final step in ['cancel', 'interrupted', 'mismatch', 'save']) {
              damaged = step == 'mismatch';
              exported.clear();
              await tester.pump(const Duration(seconds: 5));
              await tester.pumpAndSettle();
              tester.semantics.tap(find.semantics.byLabel('Действия с серверами'));
              await tester.pumpAndSettle();
              const item = 'Экспорт всех серверов';
              await tester.ensureVisible(find.text(item));
              await tester.pumpAndSettle();
              tester.semantics.tap(find.semantics.byLabel(item));
              await tester.pump();
              await tester.pump(const Duration(milliseconds: 450));
              await tester.pump();
              expect(find.text('Экспорт данных доступа'), findsOneWidget);
              final warning = find.textContaining('Экспорт не шифруется');
              expect(warning, findsOneWidget);
              final paragraph = tester.renderObject<RenderParagraph>(warning);
              final length = paragraph.text.toPlainText().length;
              final last = paragraph.getBoxesForSelection(
                  TextSelection(baseOffset: length - 1, extentOffset: length));
              expect(last.single.bottom, lessThanOrEqualTo(paragraph.size.height + 1),
                  reason: 'The full warning must be readable before export');
              if (accessible) {
                await Scrollable.ensureVisible(tester.element(warning), alignment: 1);
                await tester.pump();
                final bottom = tester.getBottomLeft(warning).dy;
                expect(bottom, greaterThan(0));
                expect(bottom, lessThanOrEqualTo(tester.getTopLeft(find.text('Отмена')).dy));
              }
              expect(exported, isEmpty);
              if (step == 'interrupted') {
                tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
                await tester.pump();
                tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
                await tester.pump();
              }
              final action = step == 'cancel' ? 'Отмена' : 'Продолжить';
              await tester.ensureVisible(find.text(action));
              await tester.pump(const Duration(milliseconds: 250));
              tester.semantics.tap(find.semantics.byLabel(action));
              await tester.pumpAndSettle();
              expect(exported, step == 'save' || damaged ? [true] : isEmpty);
              if (damaged) {
                expect(find.textContaining('Содержимое файла не совпало'), findsWidgets);
                expect(find.textContaining('provider-private'), findsNothing);
                expect(find.textContaining('JSON сохранён'), findsNothing);
              } else if (step == 'save') {
                expect(find.textContaining('Файл JSON сохранён и проверен'), findsWidgets);
              }
              expect(saved == before, isTrue);
            }
          }
        }
        expect(starts, 0);
        expect(writes, 2);
        await tester.pumpWidget(const SizedBox.shrink());
      },
    );
  }
}
