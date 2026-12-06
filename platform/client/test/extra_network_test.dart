import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/extra_network.dart';

void main() {
  final profile = jsonEncode({'inbounds': [{'type': 'tun', 'tag': 'tun'}],
    'outbounds': [{'type': 'vless', 'tag': 'vpn'}],
    'route': {'final': 'vpn', 'rules': [{'port': 53, 'action': 'hijack-dns'}]}});
  test('default is unchanged; authenticated loopback proxy and rules apply', () {
    expect(applyExtraNetwork(profile, const ExtraNetwork()), profile);
    final raw = applyExtraNetwork(profile, const ExtraNetwork(socks: true,
      username: 'test', password: 'test-only-password',
      rules: [CustomRule(RouteMatch.domain, RouteAction.block, 'example.test'),
        CustomRule(RouteMatch.cidr, RouteAction.direct, '192.0.2.0/24')]));
    final root = jsonDecode(raw);
    expect(root['inbounds'].last['listen'], '127.0.0.1');
    expect(root['inbounds'].last['users'].single['username'], 'test');
    expect(root['route']['rules'][1]['action'], 'hijack-dns');
    expect(root['route']['rules'][2]['action'], 'reject');
    expect(root['outbounds'].last['type'], 'direct');
    expect(jsonDecode(profile)['outbounds'].length, 1);
  });
  test('reject invalid port, unauthenticated listener, invalid route', () {
    expect(() => applyExtraNetwork(profile, const ExtraNetwork(socks: true)), throwsFormatException);
    expect(() => applyExtraNetwork(profile, const ExtraNetwork(rules: [
      CustomRule(RouteMatch.cidr, RouteAction.direct, '0.0.0.0/0')])), throwsFormatException);
    expect(() => ExtraNetwork.fromJson(const ExtraNetwork(socksPort: 0).toJson()), throwsFormatException);
  });
}
