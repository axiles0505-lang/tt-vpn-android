import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/app_routing.dart';

const original = '{"inbounds":[{"type":"tun","exclude_package":["old.app"]}],"outbounds":[{"type":"hysteria2"}],"route":{"final":"proxy"}}';
const own = 'com.ttvpn.platform';
Map tun(String result) => jsonDecode(result)['inbounds'][0] as Map;

void main() {
  test('selected mode admits only installed selected packages and diagnostics', () {
    final result = withAppRouting(original, AppRoutingMode.selected,
      {'youtube.app', 'not.installed'}, {'youtube.app', 'bank.app'}, ownPackage: own);
    expect(tun(result)['include_package'], [own, 'youtube.app']);
    expect(tun(result).containsKey('exclude_package'), false);
    expect(jsonDecode(result)['route']['final'], 'proxy');
  });
  test('empty or missing selection cannot silently become an unrestricted VPN', () {
    expect(() => withAppRouting(original, AppRoutingMode.selected,
      {'missing.app'}, {'bank.app'}, ownPackage: own), throwsStateError);
  });
  test('except and all modes replace original package selectors explicitly', () {
    final result = withAppRouting(original, AppRoutingMode.except,
      {'bank.app', own}, {'bank.app', own}, ownPackage: own);
    expect(tun(result)['exclude_package'], ['bank.app']);
    final all = withAppRouting(original, AppRoutingMode.all, {}, {}, ownPackage: own);
    expect(tun(all).containsKey('include_package'), false);
    expect(tun(all).containsKey('exclude_package'), false);
  });
}
