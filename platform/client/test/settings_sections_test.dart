import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/settings_sections.dart';

void main() {
  testWidgets('advanced options are opt-in and unavailable controls are informational', (tester) async {
    bool advanced = false;
    bool compact = false;
    await tester.pumpWidget(MaterialApp(theme: ThemeData.dark(), home: Scaffold(
      body: StatefulBuilder(builder: (context, setState) => SingleChildScrollView(
        child: SettingsSections(compact: compact, onCompact: (v) => setState(() => compact = v),
          showAdvanced: advanced, onAdvanced: (v) => setState(() => advanced = v),
          canReset: false, onReset: () {}, coreVersion: '1.14.4', onSubscription: () {}))),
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
