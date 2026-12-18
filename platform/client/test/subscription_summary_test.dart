import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/language.dart';
import 'package:tt_vpn/subscription_summary.dart';
import 'package:tt_vpn/subscription_usage.dart';

void main() {
  testWidgets('remaining quota uses both directions and never goes negative',
      (tester) async {
    Future<void> render(SubscriptionUsage usage) async {
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: MediaQuery(
          data: MediaQueryData(textScaler: TextScaler.linear(1.6)),
          child: SizedBox(width: 210, child: SubscriptionSummary(usage)),
        )),
      ));
      expect(tester.takeException(), isNull);
    }

    final meter = find.byType(LinearProgressIndicator);
    await render(const SubscriptionUsage(
        upload: 10, download: 65, total: 100, expires: 1));
    expect(find.text('Осталось 25 Б'), findsOneWidget);
    expect(find.textContaining('Срок до'), findsOneWidget);
    expect(tester.widget<LinearProgressIndicator>(meter).value, .25);
    await render(const SubscriptionUsage(upload: 21, download: 80, total: 100));
    expect(find.text('Осталось 0 Б'), findsOneWidget);
    expect(tester.widget<LinearProgressIndicator>(meter).value, 0);
    await render(const SubscriptionUsage(download: 1, total: 10));
    expect(meter, findsNothing);
    expect(find.textContaining('Осталось'), findsNothing);
    expect(find.text('Лимит 10 Б'), findsOneWidget);
    final old = appLanguage.value;
    addTearDown(() => appLanguage.value = old);
    appLanguage.value = AppLanguage.en;
    await render(const SubscriptionUsage(upload: 10, download: 15, total: 0));
    expect(find.text('Unlimited'), findsOneWidget);
    expect(find.text('25 B used'), findsOneWidget);
    expect(meter, findsNothing);
    await render(const SubscriptionUsage(upload: 1, download: 1));
    expect(find.text('Unlimited'), findsNothing);
    expect(find.text('2 B used'), findsOneWidget);
    expect(meter, findsNothing);
  });
}
