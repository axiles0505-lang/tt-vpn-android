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
  test('LAN is opt-in and appends private-address rule after provider DNS rules', () {
    final input = jsonDecode(original) as Map<String, dynamic>;
    input['route']['rules'] = [{'port': 53, 'action': 'hijack-dns'}];
    input['outbounds'].add({'type': 'direct', 'tag': 'tt-lan-direct'});
    final raw = jsonEncode(input);
    expect(applyNetworkOptions(raw, const NetworkOptions()), raw);
    final data = jsonDecode(applyNetworkOptions(raw, const NetworkOptions(allowLan: true)));
    expect(data['route']['final'], 'proxy');
    expect(data['route']['rules'][0], input['route']['rules'][0]);
    final lan = data['route']['rules'][1];
    expect(lan['outbound'], 'tt-lan-direct-1');
    expect(lan['rules'][0]['ip_cidr'], ['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','fc00::/7']);
    expect(lan['rules'][1], {'port': [53, 853], 'invert': true});
    expect(data['outbounds'].last, {'type': 'direct', 'tag': 'tt-lan-direct-1'});
    expect(data['dns'], input['dns']);
    expect(data['inbounds'], input['inbounds']);
  });
  test('LAN persistence migrates old preferences and rejects malformed overrides', () {
    final old = const NetworkOptions().toJson()..remove('allowLan');
    expect(NetworkOptions.fromJson(old).allowLan, false);
    expect(NetworkOptions.fromJson(const NetworkOptions(allowLan: true).toJson()).allowLan, true);
    expect(() => NetworkOptions.fromJson(old..['allowLan'] = 'true'), throwsFormatException);
    expect(() => applyNetworkOptions('{}', const NetworkOptions(allowLan: true)), throwsFormatException);
  });

  test('VLESS TCP keepalive and XUDP preserve Hysteria and authentication', () {
    final data = jsonDecode(applyNetworkOptions(original,
      const NetworkOptions(tcpKeepAlive: 60, udpEncoding: UdpEncoding.xudp)));
    expect(data['outbounds'][0], jsonDecode(original)['outbounds'][0]);
    expect(data['outbounds'][1]['tcp_keep_alive'], '60s');
    expect(data['outbounds'][1]['disable_tcp_keep_alive'], false);
    expect(data['outbounds'][1]['packet_encoding'], 'xudp');
  });
  test('Mux is explicit and cannot be combined with a packet encoding override', () {
    final data = jsonDecode(applyNetworkOptions(original,
      const NetworkOptions(mux: MuxPreference.smux)));
    expect(data['outbounds'][1]['multiplex'], {'enabled': true, 'protocol': 'smux'});
    expect(() => applyNetworkOptions(original, const NetworkOptions(
      mux: MuxPreference.smux, udpEncoding: UdpEncoding.xudp)), throwsFormatException);
  });
  test('Vision flow cannot be rewritten or combined with incompatible options', () {
    final data = jsonDecode(original);
    data['outbounds'][1]['flow'] = 'xtls-rprx-vision';
    final profile = jsonEncode(data);
    expect(() => applyNetworkOptions(profile, const NetworkOptions(mux: MuxPreference.yamux)), throwsFormatException);
    expect(() => applyNetworkOptions(profile, const NetworkOptions(udpEncoding: UdpEncoding.plain)), throwsFormatException);
    final edited = jsonDecode(applyNetworkOptions(profile, const NetworkOptions(
      mux: MuxPreference.disabled, udpEncoding: UdpEncoding.xudp)));
    expect(edited['outbounds'][1]['flow'], 'xtls-rprx-vision');
  });
  test('old preferences retain original transport parameters', () {
    final old = const NetworkOptions().toJson()
      ..remove('mux')..remove('udpEncoding')..remove('tcpKeepAlive');
    expect(NetworkOptions.fromJson(old).isDefault, true);
    expect(() => applyNetworkOptions(original, const NetworkOptions(tcpKeepAlive: 1)), throwsFormatException);
  });

  test('uTLS override preserves REALITY key, SNI and TLS verification', () {
    final data = jsonDecode(original);
    data['outbounds'][1]['tls'] = {
      'enabled': true, 'insecure': false, 'server_name': 'example.test',
      'reality': {'enabled': true, 'public_key': 'synthetic', 'short_id': '0123'},
      'utls': {'enabled': true, 'fingerprint': 'chrome'},
    };
    final result = jsonDecode(applyNetworkOptions(jsonEncode(data), const NetworkOptions(
      fingerprint: TlsFingerprint.firefox, tlsFragmentation: TlsFragmentation.record)));
    final tls = result['outbounds'][1]['tls'];
    expect(tls['utls']['fingerprint'], 'firefox');
    expect(tls['reality'], data['outbounds'][1]['tls']['reality']);
    expect(tls['server_name'], 'example.test');
    expect(tls['insecure'], false);
    expect(tls.containsKey('record_fragment'), false);
    expect(result['outbounds'][0], data['outbounds'][0]);
  });
  test('ordinary TLS fragmentation does not enable uTLS or change TLS trust', () {
    final data = jsonDecode(original);
    data['outbounds'][1]['tls'] = {'enabled': true, 'insecure': false};
    final result = jsonDecode(applyNetworkOptions(jsonEncode(data), const NetworkOptions(
      fingerprint: TlsFingerprint.chrome, tlsFragmentation: TlsFragmentation.record)));
    final tls = result['outbounds'][1]['tls'];
    expect(tls['record_fragment'], true);
    expect(tls['fragment'], false);
    expect(tls['insecure'], false);
    expect(tls.containsKey('utls'), false);
  });
  test('TLS overrides preserve legacy preferences and ignore non-TCP transport', () {
    final old = const NetworkOptions().toJson()..remove('fingerprint')..remove('tlsFragmentation');
    expect(NetworkOptions.fromJson(old).isDefault, true);
    final data = jsonDecode(original);
    data['outbounds'][1]['transport'] = {'type': 'ws'};
    data['outbounds'][1]['tls'] = {'enabled': true, 'utls': {'enabled': true, 'fingerprint': 'chrome'}};
    final result = jsonDecode(applyNetworkOptions(jsonEncode(data), const NetworkOptions(
      fingerprint: TlsFingerprint.firefox, tlsFragmentation: TlsFragmentation.tcp)));
    expect(result, data);
  });

}
