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
  setUp(() {
    saved = null;
    starts = 0;
    failSave = false;
    appLanguage.value = AppLanguage.ru;
    messenger.setMockMethodCallHandler(events, (_) async => null);
    messenger.setMockMethodCallHandler(native, (call) async {
      if (call.method == 'getVersion') return 'synthetic';
      if (call.method == 'getStatus') return {'state': 'disconnected'};
      if (call.method == 'start') starts++;
      return null;
    });
    messenger.setMockMethodCallHandler(bridge, (call) async {
      if (call.method == 'loadProfiles') return saved;
      if (call.method == 'saveProfiles') {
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
  Future<void> start(WidgetTester tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(const TTApp());
    await tester.pumpAndSettle();
  }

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
