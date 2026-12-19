import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/language.dart';
import 'package:tt_vpn/settings_sections.dart';
import 'package:tt_vpn/network_options.dart';
import 'package:tt_vpn/network_options_page.dart';
import 'package:tt_vpn/app_routing_page.dart';
import 'package:tt_vpn/traffic_stats.dart';

void main() {
  setUp(() => appLanguage.value = AppLanguage.ru);
  tearDown(() => appLanguage.value = AppLanguage.ru);
  test('server counts use singular, plural and Russian teen forms', () {
    expect([1, 2, 4, 5, 11, 12, 14, 21, 22, 111].map(serverCount), [
      '1 сервер', '2 сервера', '4 сервера', '5 серверов', '11 серверов',
      '12 серверов', '14 серверов', '21 сервер', '22 сервера', '111 серверов',
    ]);
    appLanguage.value = AppLanguage.en;
    expect(serverCount(1), '1 server');
    expect(serverCount(2), '2 servers');
  });

  test('language preference defaults to Russian and accepts English', () {
    expect(parseLanguage(null), AppLanguage.ru);
    expect(parseLanguage('unknown'), AppLanguage.ru);
    expect(parseLanguage('en'), AppLanguage.en);
    expect(tt('Проверка', 'Check'), 'Проверка');
    appLanguage.value = AppLanguage.en;
    expect(tt('Проверка', 'Check'), 'Check');
    expect(formatTraffic(1024), '1.0 KiB');
  });
  testWidgets('language selector changes settings without restarting', (tester) async {
    await tester.pumpWidget(MaterialApp(home: Scaffold(
      body: ValueListenableBuilder<AppLanguage>(valueListenable: appLanguage,
        builder: (context, language, child) => SingleChildScrollView(child: SettingsSections(
          compact: false, onCompact: (_) {}, showAdvanced: false, onAdvanced: (_) {},
          canReset: false, onReset: () {}, coreVersion: '1.14.4',
          onLanguage: (value) => appLanguage.value = value,
        ))),
    )));
    expect(find.text('Язык'), findsOneWidget);
    await tester.tap(find.byType(DropdownButton<AppLanguage>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('English').last);
    await tester.pumpAndSettle();
    expect(appLanguage.value, AppLanguage.en);
    expect(find.text('Language'), findsOneWidget);
    expect(find.text('Advanced settings'), findsOneWidget);
    expect(find.text('Язык'), findsNothing);
  });
  testWidgets('English network editor and routing page have translated titles', (tester) async {
    appLanguage.value = AppLanguage.en;
    await tester.pumpWidget(const MaterialApp(home: NetworkOptionsPage(initial: NetworkOptions())));
    expect(find.text('Network options'), findsOneWidget);
    expect(find.text('DNS strategy'), findsOneWidget);
    await tester.pumpWidget(const MaterialApp(home: AppRoutingPage(apps: [])));
    await tester.pumpAndSettle();
    expect(find.text('App routing'), findsOneWidget);
    expect(find.text('VPN mode'), findsOneWidget);
  });
}
