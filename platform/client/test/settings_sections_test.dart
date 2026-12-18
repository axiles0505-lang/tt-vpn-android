import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/appearance.dart';
import 'package:tt_vpn/language.dart';
import 'package:tt_vpn/settings_sections.dart';

void main() {
  for (final language in AppLanguage.values) {
    testWidgets('large text still allows changing the font on a narrow screen (${language.name})',
        (tester) async {
      final previous = appLanguage.value;
      appLanguage.value = language;
      addTearDown(() => appLanguage.value = previous);
      tester.view.physicalSize = const Size(320, 740);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      tester.platformDispatcher.textScaleFactorTestValue = 2;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      var size = AppFontSize.normal;
      await tester.pumpWidget(MaterialApp(home: Scaffold(
        body: StatefulBuilder(builder: (context, update) => SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 20),
          child: SettingsSections(
            compact: false, onCompact: (_) {}, showAdvanced: false, onAdvanced: (_) {},
            canReset: false, onReset: () {}, coreVersion: 'fixture',
            fontSize: size, onFontSize: (value) => update(() => size = value),
          ))),
      )));
      final dropdown = find.byType(DropdownButton<AppFontSize>);
      await tester.ensureVisible(dropdown);
      await tester.pumpAndSettle();
      expect(tester.getTopLeft(dropdown).dy, greaterThanOrEqualTo(
          tester.getBottomLeft(find.text(tt('Размер шрифта', 'Font size'))).dy));
      await tester.tap(dropdown);
      await tester.pumpAndSettle();
      final option = find.text(tt('Крупный', 'Large')).last;
      await tester.ensureVisible(option);
      await tester.pumpAndSettle();
      await tester.tap(option);
      await tester.pumpAndSettle();
      expect(size, AppFontSize.large);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('advanced options are opt-in and unavailable controls are informational', (tester) async {
    bool advanced = false;
    bool compact = false;
    await tester.pumpWidget(MaterialApp(theme: ThemeData.dark(), home: Scaffold(
      body: StatefulBuilder(builder: (context, setState) => SingleChildScrollView(
        child: SettingsSections(compact: compact, onCompact: (v) => setState(() => compact = v),
          showAdvanced: advanced, onAdvanced: (v) => setState(() => advanced = v),
          canReset: false, onReset: () {}, coreVersion: '1.14.4'))),
    )));
    expect(find.text('Фрагментация / шумы'), findsNothing);
    await tester.tap(find.text('Расширенные настройки'));
    await tester.pumpAndSettle();
    expect(advanced, isTrue);
    expect(find.text('Фрагментация / шумы'), findsOneWidget);
    expect(find.byType(SwitchListTile), findsNWidgets(2));
    await tester.tap(find.text('Компактный главный экран'));
    await tester.pumpAndSettle();
    expect(compact, isTrue);
  });
}
