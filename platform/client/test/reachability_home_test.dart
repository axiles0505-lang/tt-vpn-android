import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/appearance.dart';
import 'package:tt_vpn/main.dart';

void main() {
  testWidgets('native connection alone is neutral; failed HTTPS turns amber', (tester) async {
    const native = MethodChannel('dev.idy.sing_box_flutter/methods');
    const events = MethodChannel('dev.idy.sing_box_flutter/events');
    const bridge = MethodChannel('com.ttvpn.platform/widget');
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    var nativeStops = 0;
    messenger.setMockMethodCallHandler(events, (_) async => null);
    messenger.setMockMethodCallHandler(native, (call) async {
      if (call.method == 'getVersion') return 'fixture';
      if (call.method == 'getStatus') return {'state': 'connected'};
      if (call.method == 'stop') nativeStops++;
      return null;
    });
    messenger.setMockMethodCallHandler(bridge, (call) async {
      if (call.method == 'loadProfiles') return null;
      if (call.method == 'vpnProtectionStatus') return <String, bool?>{};
      return null;
    });
    addTearDown(() {
      for (final channel in [native, events, bridge]) {
        messenger.setMockMethodCallHandler(channel, null);
      }
    });
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    tester.view.physicalSize = const Size(400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(const TTApp());
    await tester.pumpAndSettle();

    final headline = find.text('ТУННЕЛЬ ВКЛЮЧЁН');
    final retry = find.text('Проверить интернет');
    expect(headline, findsOneWidget);
    expect(find.text('Трафик не проверен'), findsOneWidget);
    expect(tester.widget<Text>(headline).style?.color, ttMuted(tester.element(headline)));
    expect(find.text('VPN ПОДКЛЮЧЁН'), findsNothing);

    await HttpOverrides.runZoned(() => tester.tap(retry),
      createHttpClient: (_) => throw StateError('synthetic HTTPS failure'));
    await tester.pumpAndSettle();
    expect(headline, findsOneWidget);
    expect(find.text('Проверка интернета не пройдена'), findsOneWidget);
    expect(tester.widget<Text>(headline).style?.color, Colors.orangeAccent);
    expect(retry, findsOneWidget);
    expect(nativeStops, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
