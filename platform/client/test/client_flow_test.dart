import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/backup_prompt.dart';
import 'package:tt_vpn/language.dart';
import 'package:tt_vpn/main.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/saved_subscription.dart';
import 'package:tt_vpn/subscription_batch.dart';
import 'package:tt_vpn/subscription_catalog.dart';
import 'package:tt_vpn/subscription_usage.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const native = MethodChannel('dev.idy.sing_box_flutter/methods');
  const events = MethodChannel('dev.idy.sing_box_flutter/events');
  const bridge = MethodChannel('com.ttvpn.platform/widget');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  String? saved;
  var starts = 0;
  bool failSave = false;
  bool stale = false;
  bool refusePause = false;
  Completer<bool>? delayedWrite;
  bool failRead = false;
  int loads = 0;
  int writes = 0;
  final widgetSelections = <Object?>[];
  final screenProtection = <bool>[];
  setUp(() {
    saved = null;
    starts = 0;
    failSave = false;
    stale = false;
    refusePause = false;
    delayedWrite = null;
    failRead = false;
    loads = 0;
    writes = 0;
    widgetSelections.clear();
    screenProtection.clear();
    appLanguage.value = AppLanguage.ru;
    messenger.setMockMethodCallHandler(events, (_) async => null);
    messenger.setMockMethodCallHandler(native, (call) async {
      if (call.method == 'getVersion') return 'synthetic';
      if (call.method == 'getStatus') return {'state': 'disconnected'};
      if (call.method == 'start') starts++;
      return null;
    });
    messenger.setMockMethodCallHandler(bridge, (call) async {
      if (call.method == 'protectScreen') screenProtection.add(call.arguments as bool);
      if (call.method == 'loadProfiles') {
        loads++;
        if (failRead) throw PlatformException(code: 'profile_storage');
        return saved;
      }
      if (call.method == 'selectProfile') {
        widgetSelections.add(call.arguments);
        if (refusePause && call.arguments == null) return false;
      }
      if (call.method == 'saveProfiles' || call.method == 'resetUnreadableProfiles') {
        writes++;
        if (stale) throw PlatformException(code: 'profile_changed');
        if (writes == 1 && delayedWrite != null && !await delayedWrite!.future) {
          return false;
        }
        if (failSave) return false;
        saved = call.arguments as String;
      }
      if (call.method == 'vpnProtectionStatus') return <String, bool?>{};
      return true;
    });
  });
  tearDown(() {
    for (final channel in [native, events, bridge]) {
      messenger.setMockMethodCallHandler(channel, null);
    }
  });
  Future<void> start(WidgetTester tester,
      {DateTime Function() now = DateTime.now}) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(TTApp(now: now));
    await tester.pumpAndSettle();
  }

  Map<String, Object?> snapshot() {
    final library = ProfileLibrary();
    final selected = library.add(
        'Saved NL',
        parseSubscriptionBatch('hy2://demo@demo.invalid:443')
            .profiles
            .single
            .config);
    library.toggleFavorite(selected);
    final source = SavedSubscription(Uri.parse('https://unit.invalid/sub'),
        title: 'Saved source');
    final sources = SubscriptionCatalog()..put(source, members: [selected]);
    return {
      'autoProbe': false,
      'library': library.snapshot(),
      'subscriptions': sources.snapshot(library),
    };
  }

  final deadline = DateTime.utc(2027, 1, 4, 12);

  String withExpiries(List<DateTime?> times) {
    final data = snapshot();
    final library = ProfileLibrary()..restore(data['library']);
    final sources = SubscriptionCatalog();
    for (final (i, time) in times.indexed) {
      final source = SavedSubscription(
        Uri.https('source-$i.invalid', '/subscription'),
        title: 'Source $i',
        usage: SubscriptionUsage(
          expires: time == null ? 0 : time.millisecondsSinceEpoch ~/ 1000,
        ),
      );
      sources.put(source, members: library.items);
    }
    data['subscriptions'] = sources.snapshot(library);
    return jsonEncode(data);
  }

  const soon = 'До окончания подписки не более 72 часов';
  const expired = 'Срок подписки истёк';

  testWidgets('open offline tab crosses both date boundaries without a write',
      (tester) async {
    var now = deadline.subtract(const Duration(hours: 72, seconds: 1));
    saved = withExpiries([deadline]);
    await start(tester, now: () => now);
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    expect(find.text(soon), findsNothing);
    final before = saved;
    final beforeWrites = writes;
    final beforeSelections = widgetSelections.length;
    final group = tester.element(find.byType(ExpansionTile));
    final beforeTick = group.widget;
    await tester.pump(const Duration(seconds: 2));
    expect(group.widget, same(beforeTick));
    now = deadline.subtract(const Duration(days: 3));
    await tester.pump(const Duration(seconds: 1));
    expect(find.text(soon), findsOneWidget);
    expect(find.text(expired), findsNothing);
    now = deadline.subtract(const Duration(milliseconds: 1));
    await tester.pump(const Duration(seconds: 1));
    expect(find.text(soon), findsOneWidget);
    now = deadline;
    await tester.pump(const Duration(seconds: 1));
    expect(find.text(expired), findsOneWidget);
    expect(tester.semantics.find(find.text(expired)).flagsCollection.isLiveRegion, isTrue);
    expect(find.text(soon), findsNothing);
    now = deadline.subtract(const Duration(days: 4));
    await tester.pump(const Duration(seconds: 1));
    expect(find.text(expired), findsNothing);
    expect(find.text(soon), findsNothing);
    expect(saved, before);
    expect(writes, beforeWrites);
    expect(widgetSelections.length, beforeSelections);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('foreground return catches up without reconnect or subscription reload',
      (tester) async {
    var now = deadline.subtract(const Duration(seconds: 5));
    saved = withExpiries([deadline]);
    await start(tester, now: () => now);
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    expect(find.text(soon), findsOneWidget);
    final before = saved;
    final loadCount = loads;
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    await tester.pump();
    now = deadline;
    await tester.pump(const Duration(seconds: 6));
    expect(find.text(expired), findsNothing);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(find.text(expired), findsOneWidget);
    expect(find.text(soon), findsNothing);
    expect(saved, before);
    expect(loads, loadCount);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('deadline filter follows clock changes without moving expansion or exposing URLs',
      (tester) async {
    var now = deadline;
    saved = withExpiries([
      null, deadline, deadline.add(const Duration(hours: 72)),
      deadline.add(const Duration(hours: 73)),
    ]);
    await start(tester, now: () => now);
    final before = saved;
    final nav = find.byIcon(Icons.layers_outlined).last;
    expect(find.descendant(of: find.byType(Badge), matching: find.text('2')), findsOneWidget);
    await tester.tap(nav);
    await tester.pumpAndSettle();
    expect(find.text('1 сервер · source-0.invalid'), findsOneWidget);
    await tester.tap(find.text('Source 0'));
    await tester.pumpAndSettle();
    expect(find.byTooltip('Обновить'), findsOneWidget);
    for (final tile in tester.widgetList<ExpansionTile>(find.byType(ExpansionTile))) {
      expect(tile.key.toString().contains('source-'), isFalse);
    }
    await tester.tap(find.text('Проверить срок · 2'));
    await tester.pumpAndSettle();
    expect(find.text('Source 0'), findsNothing);
    expect(find.text('Source 1'), findsOneWidget);
    expect(find.text('Source 2'), findsOneWidget);
    expect(find.text('Source 3'), findsNothing);
    expect(find.byTooltip('Обновить'), findsNothing);
    expect(find.text('Обновить показанные'), findsOneWidget);
    expect(find.text('Обновить все'), findsNothing);
    expect(find.text(soon), findsOneWidget);
    expect(find.text(expired), findsOneWidget);
    now = deadline.add(const Duration(hours: 1));
    await tester.pump(const Duration(seconds: 1));
    expect(find.text('Проверить срок · 3'), findsOneWidget);
    expect(find.text('Source 3'), findsOneWidget);
    now = deadline.subtract(const Duration(days: 4));
    await tester.pump(const Duration(seconds: 1));
    expect(find.byType(FilterChip), findsNothing);
    expect(find.byType(ExpansionTile), findsNWidgets(4));
    now = deadline;
    await tester.pump(const Duration(seconds: 1));
    expect(find.byType(ExpansionTile), findsNWidgets(4));
    expect(find.text('Обновить все'), findsOneWidget);
    expect(saved, before);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('deadline controls fit a 320 point screen at double text size',
      (tester) async {
    saved = withExpiries([deadline, null]);
    tester.platformDispatcher.textScaleFactorTestValue = 2;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await start(tester, now: () => deadline);
    tester.view.physicalSize = const Size(320, 720);
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    await tester.tap(find.byType(FilterChip));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    await tester.ensureVisible(find.text(expired));
    await tester.pumpAndSettle();
    expect(find.text(expired).hitTestable(), findsOneWidget);
    expect(find.text('Source 1'), findsNothing);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('a failed read followed by a missing file cannot empty the store',
      (tester) async {
    final original = jsonEncode(snapshot());
    saved = original;
    failRead = true;
    await start(tester);
    final retry = find.text('Прочитать снова');
    expect(retry, findsOneWidget);
    expect(find.text('Первое подключение'), findsNothing);
    expect(saved, original);
    failRead = false;
    saved = null;
    await tester.tap(retry);
    await tester.pumpAndSettle();
    expect(retry, findsOneWidget);
    expect(widgetSelections.whereType<String>(), isEmpty);
    saved = original;
    await tester.tap(retry);
    await tester.pumpAndSettle();
    expect(retry, findsNothing);
    expect(find.text('Saved NL'), findsOneWidget);
    expect(widgetSelections.last, isA<String>());
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    expect(find.text('Подписки · 1'), findsOneWidget);
    expect(find.text('Saved source'), findsOneWidget);
    expect(loads, 3);
    expect(writes, 0);
    expect(starts, 0);
    expect(saved, original);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('invalid routing and invalid group never apply partial data',
      (tester) async {
    final data = snapshot();
    saved = jsonEncode({
      ...data,
      'language': 'en',
      'appRouting': {
        'mode': 'selected',
        'packages': [1]
      }
    });
    await start(tester);
    final retry = find.text('Прочитать снова');
    expect(retry, findsOneWidget);
    expect(appLanguage.value, AppLanguage.ru);
    expect(find.text('Saved NL'), findsNothing);
    final damaged = jsonEncode({
      ...data,
      'subscriptions': [
        {
          'source': {'url': 'https://unit.invalid/sub', 'autoRefresh': false},
          'members': [10]
        }
      ]
    });
    saved = damaged;
    await tester.tap(retry);
    await tester.pumpAndSettle();
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    expect(retry, findsOneWidget);
    expect(find.text('Saved source'), findsNothing);
    expect(widgetSelections.whereType<String>(), isEmpty);
    expect(saved, damaged);
    expect(writes, 0);
    expect(starts, 0);
    saved = jsonEncode(data);
    await tester.tap(retry);
    await tester.pumpAndSettle();
    expect(retry, findsNothing);
    expect(find.text('Подписки · 1'), findsOneWidget);
    expect(writes, 0);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  Future<void> tapSetting(WidgetTester tester, String label) async {
    final control = find.text(label);
    if (control.evaluate().isEmpty) {
      await tester.scrollUntilVisible(
          control, label.startsWith('Компактный') ? -380 : 380,
          scrollable: find.byType(Scrollable).first);
    }
    await tester.ensureVisible(control);
    await tester.pump(const Duration(milliseconds: 350));
    await tester.tap(control);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 450));
  }

  Future<void> openList(WidgetTester tester) async {
    await tapSetting(tester, 'Все серверы · 1');
    await tester.pumpAndSettle();
    expect(find.text('VPN-профили'), findsOneWidget);
  }

  for (final success in [true, false]) {
    testWidgets('favorite stays committed during a pending write ($success)',
        (tester) async {
      final original = snapshot();
      saved = jsonEncode(original);
      delayedWrite = Completer<bool>();
      await start(tester);
      await openList(tester);
      final remove = find.byTooltip('Убрать из избранного').last;
      await tester.ensureVisible(remove);
      await tester.pumpAndSettle();
      await tester.tap(remove);
      await tester.pump();
      expect(writes, 1);
      expect(find.byTooltip('В избранное'), findsNothing);
      expect(saved, jsonEncode(original));
      // Leave the sheet and change appearance while encrypted storage is busy.
      await tester.binding.handlePopRoute();
      await tester.pump(const Duration(milliseconds: 450));
      await tester.pump(const Duration(milliseconds: 450));
      expect(find.text('VPN-профили'), findsNothing);
      await tester.tap(find.byIcon(Icons.tune).last);
      await tester.pump(const Duration(milliseconds: 400));
      await tapSetting(tester, 'Компактный главный экран');
      expect(writes, 1);
      delayedWrite!.complete(success);
      await tester.pumpAndSettle();
      expect(writes, 2);
      final persisted = jsonDecode(saved!);
      expect(persisted['compact'], isTrue);
      expect(persisted['library']['items'].single['favorite'] == true, !success);
      expect(persisted['library']['selected'], 0);
      expect(persisted['subscriptions'], original['subscriptions']);
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
      await start(tester);
      expect(find.byTooltip(success ? 'В избранное' : 'Убрать из избранного'), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('favorite filter keeps the row after a failed save and allows retry',
      (tester) async {
    final original = jsonEncode(snapshot());
    saved = original;
    await start(tester);
    await openList(tester);
    await tester.tap(find.text('Только избранные'));
    await tester.pumpAndSettle();
    for (final reject in [true, false]) {
      failSave = reject;
      final remove = find.byTooltip('Убрать из избранного').last;
      await tester.ensureVisible(remove);
      await tester.pumpAndSettle();
      await tester.tap(remove);
      await tester.pumpAndSettle();
      if (reject) {
        expect(saved, original);
        expect(find.text('Серверы не найдены'), findsNothing);
        expect(find.descendant(of: find.byType(BottomSheet), matching: find.text('Избранное не изменено. Повторите попытку.')), findsOneWidget);
      }
    }
    expect(find.text('Серверы не найдены'), findsOneWidget);
    expect(writes, 2);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('dashboard favorite has one action and ignores double taps',
      (tester) async {
    final original = snapshot();
    saved = jsonEncode(original);
    delayedWrite = Completer<bool>();
    await start(tester);
    final remove = find.byTooltip('Убрать из избранного');
    await tester.ensureVisible(remove);
    await tester.pumpAndSettle();
    await tester.tap(remove);
    await tester.tap(remove);
    await tester.pump();
    expect(writes, 1);
    expect(saved, jsonEncode(original));
    delayedWrite!.complete(true);
    await tester.pumpAndSettle();
    expect(find.text('VPN-профили'), findsNothing);
    expect(find.byTooltip('В избранное'), findsOneWidget);
    expect(jsonDecode(saved!)['library']['items'].single['favorite'], isNull);
    tester.semantics.tap(find.semantics.byLabel('В избранное'));
    await tester.pumpAndSettle();
    expect(jsonDecode(saved!)['library'], original['library']);
    expect(writes, 2);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final action in ['toggle', 'edit', 'forget']) {
    for (final success in [true, false]) {
      testWidgets('subscription $action is atomic with a preference save ($success)',
          (tester) async {
        final original = snapshot();
        saved = jsonEncode(original);
        delayedWrite = Completer<bool>();
        await start(tester);
        await tester.tap(find.byIcon(Icons.layers_outlined).last);
        await tester.pumpAndSettle();
        switch (action) {
          case 'forget':
            await tapSetting(tester, 'Забыть подписку');
            await tester.tap(find.text('Отмена'));
            await tester.pumpAndSettle();
            expect(writes, 0);
            await tapSetting(tester, 'Забыть подписку');
            await tester.tap(find.text('Забыть'));
          case 'edit':
            final edit = find.byTooltip('Редактировать');
            await tester.ensureVisible(edit);
            await tester.tap(edit);
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 450));
            await tester.enterText(find.byType(TextFormField).first, 'Renamed');
            await tapSetting(tester, 'Сохранить');
          case 'toggle':
            await tapSetting(tester, 'Автообновление');
        }
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 450));
        expect(writes, 1);
        expect(saved, jsonEncode(original));
        expect(find.text('Saved source'), findsOneWidget);
        expect(tester.widget<SwitchListTile>(
            find.widgetWithText(SwitchListTile, 'Автообновление')).value, isFalse);
        await tester.tap(find.byIcon(Icons.tune).last);
        await tester.pump(const Duration(milliseconds: 400));
        await tapSetting(tester, 'Компактный главный экран');
        expect(writes, 1);
        delayedWrite!.complete(success);
        await tester.pumpAndSettle();
        final data = jsonDecode(saved!);
        expect(writes, 2);
        expect(data['compact'], isTrue);
        expect(data['library'], original['library']);
        final groups = data['subscriptions'];
        if (!success) {
          expect(groups, original['subscriptions']);
        } else if (action == 'forget') {
          expect(groups, isEmpty);
        } else {
          expect(groups.single['source']['autoRefresh'], action == 'toggle');
          expect(groups.single['source']['title'], action == 'edit' ? 'Renamed' : 'Saved source');
          expect(groups.single['members'], [0]);
        }
        expect(starts, 0);
        await tester.pumpWidget(const SizedBox.shrink());
      });
    }
  }

  const resetAll = 'Сброс локальных профилей';
  const removeOne = 'Удалить выбранный профиль';
  for (final action in [resetAll, removeOne]) {
    testWidgets('a failed $action cannot corrupt a later settings write',
        (tester) async {
      final original = snapshot();
      saved = jsonEncode(original);
      await start(tester);
      await tester.tap(find.byIcon(Icons.tune).last);
      await tester.pumpAndSettle();
      await tapSetting(tester, action);
      expect(writes, 0);
      await tester.tap(find.text('Отмена'));
      await tester.pumpAndSettle();
      expect(writes, 0);
      failSave = true;
      await tapSetting(tester, action);
      await tester.tap(find.text('Удалить'));
      await tester.pumpAndSettle();
      expect(writes, 1);
      expect(saved, jsonEncode(original));
      expect(widgetSelections.last, isA<String>());
      expect(find.text('Повторить'), findsNothing);
      failSave = false;
      await tapSetting(tester, 'Компактный главный экран');
      final persisted = jsonDecode(saved!);
      expect(writes, 2);
      expect(persisted['library'], original['library']);
      expect(persisted['subscriptions'], original['subscriptions']);
      expect(persisted['compact'], isTrue);
      await tester.pumpWidget(const SizedBox.shrink());
      await start(tester);
      expect(find.text('Saved NL'), findsOneWidget);
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    });

    testWidgets('$action requires a paused widget and current Android status',
        (tester) async {
      final original = snapshot();
      saved = jsonEncode(original);
      await start(tester);
      await tester.tap(find.byIcon(Icons.tune).last);
      await tester.pumpAndSettle();
      refusePause = true;
      await tapSetting(tester, action);
      await tester.tap(find.text('Удалить'));
      await tester.pumpAndSettle();
      expect(writes, 0);
      refusePause = false;
      await tapSetting(tester, action);
      await messenger.handlePlatformMessage(
        events.name,
        events.codec.encodeSuccessEnvelope(
            {'type': 'status', 'state': 'disconnected'}),
        null,
      );
      await tester.pump();
      await tester.tap(find.text('Удалить'));
      await tester.pumpAndSettle();
      expect(writes, 0);
      expect(saved, jsonEncode(original));
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    });

    testWidgets('$action persists only the confirmed scope', (tester) async {
      final original = snapshot();
      final library = ProfileLibrary()..restore(original['library']);
      final selected = library.selected!;
      final other = library.add('Other',
          parseSubscriptionBatch('hy2://demo@other.invalid:443').profiles.single.config);
      library.toggleFavorite(other);
      library.select(selected);
      final groups = SubscriptionCatalog()..restore(original['subscriptions'], library);
      groups.put(groups.sources.single, members: [other]);
      saved = jsonEncode({
        ...original,
        'library': library.snapshot(),
        'subscriptions': groups.snapshot(library),
        'appRouting': {'mode': 'all', 'packages': <String>[]},
      });
      await start(tester);
      await tester.tap(find.byIcon(Icons.tune).last);
      await tester.pumpAndSettle();
      await tapSetting(tester, action);
      expect(writes, 0);
      await tester.tap(find.text('Удалить'));
      await tester.pumpAndSettle();
      expect(writes, 1);
      final persisted = jsonDecode(saved!);
      if (action == resetAll) {
        expect(persisted['library']['items'], isEmpty);
        expect(persisted['subscriptions'], isEmpty);
        expect(persisted.containsKey('appRouting'), isFalse);
        expect(widgetSelections.last, isNull);
      } else {
        expect(persisted['library']['items'], hasLength(1));
        expect(persisted['library']['items'].single['favorite'], isTrue);
        expect(persisted['library']['selected'], 0);
        expect(persisted['subscriptions'].single['members'], [0]);
        expect(persisted['appRouting']['mode'], 'all');
        expect(widgetSelections.last, isA<String>());
      }
      await tester.pumpWidget(const SizedBox.shrink());
      await start(tester);
      expect(find.text('Saved NL'), findsNothing);
      expect(find.text(action == resetAll ? 'Первое подключение' : 'Other'), findsOneWidget);
      expect(writes, 1);
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  for (final success in [true, false]) {
    testWidgets('settings changed during a pending reset use the final library ($success)',
        (tester) async {
      final original = snapshot();
      saved = jsonEncode(original);
      delayedWrite = Completer<bool>();
      await start(tester);
      await tester.tap(find.byIcon(Icons.tune).last);
      await tester.pumpAndSettle();
      await tapSetting(tester, resetAll);
      await tester.tap(find.text('Удалить'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 450));
      await tapSetting(tester, 'Компактный главный экран');
      expect(writes, 1);
      expect(saved, jsonEncode(original));
      delayedWrite!.complete(success);
      await tester.pumpAndSettle();
      expect(writes, 2);
      final data = jsonDecode(saved!);
      expect(data['compact'], isTrue);
      expect(data['library'], success ? ProfileLibrary().snapshot() : original['library']);
      expect(data['subscriptions'], success ? isEmpty : original['subscriptions']);
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  Future<void> roundTrip(WidgetTester tester) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    await tester.pump();
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
  }

  testWidgets('private input and review stay usable with a keyboard and double text size',
      (tester) async {
    saved = jsonEncode(snapshot());
    tester.platformDispatcher.textScaleFactorTestValue = 2;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    addTearDown(tester.view.resetViewInsets);
    await start(tester);
    tester.view.physicalSize = const Size(320, 640);
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    await tapSetting(tester, 'Добавить');
    final field = find.byType(TextField);
    await tester.ensureVisible(field);
    await tester.enterText(field, 'hy2://synthetic@new.invalid:443#Trial');
    tester.view.viewInsets = const FakeViewPadding(bottom: 280);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 450));
    await tester.ensureVisible(field);
    await tester.pump();
    expect(tester.takeException(), isNull);
    expect(field.hitTestable(), findsOneWidget);
    expect(find.text('Далее').hitTestable(), findsOneWidget);
    await tester.tap(find.text('Далее'));
    tester.view.resetViewInsets();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 450));
    await tester.pump(const Duration(milliseconds: 450));
    expect(tester.takeException(), isNull);
    expect(find.text('Импорт серверов'), findsOneWidget);
    await tester.ensureVisible(find.text('Trial'));
    await tester.pump();
    expect(find.text('Trial').hitTestable(), findsOneWidget);
    expect(find.text('Отмена').hitTestable(), findsOneWidget);
    await tester.tap(find.text('Отмена'));
    await tester.pumpAndSettle();
    expect(writes, 0);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('subscription input reviews long JSON locally and preserves the previous selection',
      (tester) async {
    final original = snapshot();
    saved = jsonEncode(original);
    await start(tester);
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    final json = parseSubscriptionBatch('hy2://synthetic@new.invalid:443#Trial')
        .profiles.single.config.replaceFirst('{', '{${' ' * 4300}');
    for (final decision in ['Отмена', 'Добавить']) {
      await tapSetting(tester, 'Добавить');
      final field = find.byType(TextField);
      expect(tester.widget<TextField>(field).obscureText, isTrue);
      await tester.enterText(field, json);
      await tapSetting(tester, 'Далее');
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 450));
      expect(find.text('Импорт серверов'), findsOneWidget);
      expect(find.text('Загрузить профиль?'), findsNothing);
      expect(writes, 0);
      final action = find.descendant(of: find.byType(AlertDialog), matching: find.text(decision));
      await tester.tap(action);
      await tester.pumpAndSettle();
    }
    expect(screenProtection, [true, false, true, false]);
    expect(writes, 1);
    final restored = jsonDecode(saved!);
    expect(restored['library']['items'].length, 2);
    expect(restored['library']['selected'], 0);
    expect(restored['library']['items'][0]['favorite'], isTrue);
    expect(restored['subscriptions'], original['subscriptions']);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final action in ['import', 'forget', 'edit']) {
    testWidgets('returning to an old $action confirmation cannot change the library',
        (tester) async {
      final before = jsonEncode(snapshot());
      saved = before;
      await start(tester);
      await tester.tap(find.byIcon(Icons.layers_outlined).last);
      await tester.pumpAndSettle();
      String confirm;
      switch (action) {
        case 'import':
          await tapSetting(tester, 'Добавить');
          await tester.enterText(find.byType(TextField), 'hy2://synthetic@new.invalid:443#Trial');
          await tapSetting(tester, 'Далее');
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 450));
          expect(find.text('Импорт серверов'), findsOneWidget);
          confirm = 'Добавить';
        case 'edit':
          final edit = find.byTooltip('Редактировать');
          await tester.ensureVisible(edit);
          await tester.tap(edit);
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 450));
          await tester.enterText(find.byType(TextFormField).last, 'https://unit.invalid/other');
          confirm = 'Сохранить';
        default:
          await tapSetting(tester, 'Забыть подписку');
          confirm = 'Забыть';
      }
      await roundTrip(tester);
      if (action == 'import') {
        await tester.tap(find.descendant(
            of: find.byType(AlertDialog), matching: find.text(confirm)));
      } else {
        await tapSetting(tester, confirm);
      }
      await tester.pumpAndSettle();
      expect(writes, 0);
      expect(saved == before, isTrue);
      expect(starts, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('manual import publishes only after a successful storage write',
      (tester) async {
    await start(tester);
    for (final rejected in [true, false]) {
      failSave = rejected;
      await tapSetting(tester, 'Ввести вручную');
      await tester.enterText(find.byType(TextField), 'hy2://synthetic@demo.invalid:443#Trial');
      await tester.tap(find.text('Далее'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 450));
      // The secure input route stays protected until its exit animation ends.
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 450));
      expect(find.text('Импорт серверов'), findsOneWidget);
      await tester.tap(find.text('Добавить'));
      await tester.pumpAndSettle();
      if (rejected) {
        expect(saved, isNull);
        expect(find.text('Trial'), findsNothing);
        expect(find.text('Первое подключение'), findsOneWidget);
        expect(widgetSelections.whereType<String>(), isEmpty);
      } else {
        expect(find.text('Trial'), findsOneWidget);
        expect(jsonDecode(saved!)['library']['items'].single['label'], 'Trial');
        expect(widgetSelections.last, isA<String>());
      }
    }
    expect(writes, 2);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final preference in [true, false]) {
    testWidgets('stale writer reloads without replacing newer data, preference=$preference',
        (tester) async {
      saved = jsonEncode(snapshot());
      await start(tester);
      final newer = saved!.replaceFirst('Saved NL', 'New selection');
      saved = newer;
      stale = true;
      if (preference) {
        await tester.tap(find.byIcon(Icons.tune).last);
        await tester.pumpAndSettle();
        await tapSetting(tester, 'Компактный главный экран');
      } else {
        await tester.tap(find.byTooltip('Убрать из избранного'));
        await tester.pumpAndSettle();
      }
      final retry = find.text('Прочитать снова');
      expect(retry, findsOneWidget);
      expect(find.text('Повторить'), findsNothing);
      expect(widgetSelections.last, isNull);
      expect(writes, 1);
      stale = false;
      failRead = true;
      await tester.tap(retry);
      await tester.pumpAndSettle();
      expect(retry, findsOneWidget);
      failRead = false;
      await tester.tap(retry);
      await tester.pumpAndSettle();
      if (preference) {
        await tester.tap(find.byIcon(Icons.power_settings_new).last);
        await tester.pumpAndSettle();
      }
      expect(retry, findsNothing);
      expect(find.text('New selection'), findsOneWidget);
      expect(saved, newer);
      expect(writes, 1);
      expect(starts, 0);
      await tester.tap(find.byTooltip('Убрать из избранного'));
      await tester.pumpAndSettle();
      expect(writes, 2);
      expect(jsonDecode(saved!)['library']['items'].single['label'], 'New selection');
      expect(jsonDecode(saved!)['subscriptions'], jsonDecode(newer)['subscriptions']);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('a failed reset never turns retry loading into an empty write',
      (tester) async {
    final original = jsonEncode(snapshot());
    saved = original;
    failRead = true;
    await start(tester);
    await tester.tap(find.byIcon(Icons.tune).last);
    await tester.pumpAndSettle();
    final reset = find.text('Сброс локальных профилей');
    await tester.ensureVisible(reset);
    await tester.pumpAndSettle();
    await tester.tap(reset);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Отмена'));
    await tester.pumpAndSettle();
    expect(writes, 0);
    failSave = true;
    await tester.tap(reset);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Удалить'));
    await tester.pumpAndSettle();
    expect(writes, 1);
    expect(saved, original);
    failSave = false;
    failRead = false;
    await tester.tap(find.text('Прочитать снова'));
    await tester.pumpAndSettle();
    expect(writes, 1);
    expect(saved, original);
    expect(widgetSelections.last, isA<String>());
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
      'empty state, real subscriptions tab and protected restore on a narrow phone',
      (tester) async {
    await start(tester);
    expect(find.text('Первое подключение'), findsOneWidget);
    expect(find.text('Вставить из буфера'), findsOneWidget);
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    expect(find.text('Подписки · 0'), findsOneWidget);
    expect(find.text('МОЯ ПОДПИСКА'), findsNothing);
    await tester.tap(find.byIcon(Icons.tune).last);
    await tester.pumpAndSettle();
    expect(find.text('Резервная копия'), findsOneWidget);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
      'legacy data migration, warning and storage retry do not activate VPN',
      (tester) async {
    final lib = ProfileLibrary();
    final item = lib.add(
        'Local NL',
        parseSubscriptionBatch('hy2://test@demo.example:443')
            .profiles
            .single
            .config);
    final src = SavedSubscription(Uri.parse('https://unit.example/profile'),
        usage: const SubscriptionUsage(
            total: 100, download: 90, upload: 0, expires: 1));
    final sources = SubscriptionCatalog()..put(src, members: [item]);
    saved = jsonEncode({
      'autoProbe': true,
      'autoProbePolicy': 2,
      'library': lib.snapshot(),
      'subscriptions': sources.snapshot(lib)
    });
    await start(tester);
    expect(find.text('Local NL'), findsOneWidget);
    await tester.tap(find.byIcon(Icons.layers_outlined).last);
    await tester.pumpAndSettle();
    expect(find.text('Срок подписки истёк'), findsOneWidget);
    expect(find.text('Осталось не более 10% трафика'), findsOneWidget);
    final refresh = find.text('Автообновление');
    await tester.ensureVisible(refresh);
    failSave = true;
    await tester.tap(refresh);
    await tester.pumpAndSettle();
    expect(find.text('Повторить'), findsOneWidget);
    failSave = false;
    failRead = false;
    loads = 0;
    writes = 0;
    widgetSelections.clear();
    await tester.tap(find.text('Повторить'));
    await tester.pumpAndSettle();
    expect(find.text('Повторить'), findsNothing);
    final restored = jsonDecode(saved!);
    expect(restored['autoProbe'], isFalse);
    expect(restored['subscriptions'][0]['source']['autoRefresh'], isTrue);
    expect(starts, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('backup creation requires matching long passwords',
      (tester) async {
    await tester.pumpWidget(
        const MaterialApp(home: Scaffold(body: BackupPrompt(creating: true))));
    await tester.tap(find.text('Продолжить'));
    await tester.pumpAndSettle();
    expect(find.text('Нужно не менее 12 символов'), findsOneWidget);
    await tester.enterText(
        find.byType(TextFormField).first, 'synthetic-password');
    await tester.enterText(find.byType(TextFormField).last, 'wrong-password');
    await tester.tap(find.text('Продолжить'));
    await tester.pumpAndSettle();
    expect(find.text('Пароли не совпадают'), findsOneWidget);
  });
}
