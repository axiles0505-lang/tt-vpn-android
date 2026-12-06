import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/app_routing.dart';
import 'package:tt_vpn/app_routing_page.dart';

void main() {
  const apps = [
    InstalledApp('youtube', 'YouTube'),
    InstalledApp('bank', 'Bank'),
    InstalledApp('telegram', 'Telegram'),
    InstalledApp('chatgpt', 'ChatGPT'),
  ];

  test('selected apps precede unselected apps, with alphabetical order inside groups', () {
    final result = orderedApps(apps, {'youtube', 'telegram'},
        AppRoutingMode.selected, '');
    expect(result.map((a) => a.packageId), ['telegram', 'youtube', 'bank', 'chatgpt']);
    expect(apps.first.packageId, 'youtube');
  });

  test('selection changes immediately affect ordering and search still filters', () {
    final result = orderedApps(apps, {'chatgpt'},
        AppRoutingMode.selected, '');
    expect(result.map((a) => a.packageId), ['chatgpt', 'bank', 'telegram', 'youtube']);
    final search = orderedApps(apps, {'youtube'},
        AppRoutingMode.selected, ' TELE ');
    expect(search.map((a) => a.packageId), ['telegram']);
  });

  test('other modes retain alphabetical order', () {
    final result = orderedApps(apps, {'youtube'},
        AppRoutingMode.except, '');
    expect(result.map((a) => a.packageId), ['bank', 'chatgpt', 'telegram', 'youtube']);
  });
}
