import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/network_options.dart';

void main() {
  final original = jsonEncode({
    'dns': {'servers': [{'tag': 'remote', 'type': 'https', 'server': '1.1.1.1'}], 'final': 'remote'},
    'inbounds': [{'type': 'tun', 'address': ['172.19.0.1/30', 'fdfe:dcba:9876::1/126'], 'include_package': ['example.app']}],
    'outbounds': [
      {'type': 'hysteria2', 'tag': 'proxy', 'password': 'synthetic-only', 'tls': {'enabled': true, 'insecure': false}},
      {'type': 'vless', 'tag': 'other'},
    ],
    'route': {'final': 'proxy'},
  });
  test('default returns exact original', () {
    expect(applyNetworkOptions(original, const NetworkOptions()), original);
  });
  test('changes DNS strategy, MTU and Hysteria QUIC without altering unrelated fields', () {
    const options = NetworkOptions(dns: DnsPreference.ipv4Only, mtu: 1360,
      quicKeepAlive: 30, quicPmtu: QuicPmtu.disabled);
    final data = jsonDecode(applyNetworkOptions(original, options));
    expect(data['dns']['strategy'], 'ipv4_only');
    expect(data['dns']['servers'], jsonDecode(original)['dns']['servers']);
    expect(data['inbounds'][0]['mtu'], 1360);
    expect(data['inbounds'][0]['include_package'], ['example.app']);
    expect(data['inbounds'][0]['address'], jsonDecode(original)['inbounds'][0]['address']);
    expect(data['outbounds'][0]['keep_alive_period'], '30s');
    expect(data['outbounds'][0]['disable_path_mtu_discovery'], true);
    expect(data['outbounds'][0]['tls'], jsonDecode(original)['outbounds'][0]['tls']);
    expect(data['outbounds'][1], jsonDecode(original)['outbounds'][1]);
    expect(NetworkOptions.fromJson(options.toJson()).toJson(), options.toJson());
  });
  test('reject invalid overrides and missing DNS or TUN', () {
    expect(() => applyNetworkOptions(original, const NetworkOptions(mtu: 500)), throwsFormatException);
    expect(() => applyNetworkOptions('{}', const NetworkOptions(dns: DnsPreference.ipv4Only)), throwsFormatException);
    expect(() => applyNetworkOptions('{}', const NetworkOptions(mtu: 1280)), throwsFormatException);
    expect(NetworkOptions.fromJson(null).isDefault, true);
  });
}
