import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/tcp_probe.dart';

LocalProfile profile(List<Object?> outbounds, {List<Object?> endpoints = const []}) =>
  LocalProfile('test', jsonEncode({'outbounds': outbounds, 'endpoints': endpoints}));

Map<String, Object> outbound(String type) => {'type': type, 'server': 'example.test', 'server_port': 443};

void main() {
  test('only simple TCP remote endpoints can be tested', () {
    final target = tcpTarget(profile([outbound('vless'), {'type': 'direct'}]))!;
    expect(target.host, 'example.test');
    expect(target.port, 443);
    expect(tcpTarget(profile([outbound('shadowsocks')])), isNotNull);
    expect(tcpTarget(profile([outbound('hysteria2')])), isNull);
    expect(tcpTarget(profile([outbound('vless'), outbound('vless')])), isNull);
    expect(tcpTarget(profile([outbound('vless')], endpoints: [{'type': 'wireguard'}])), isNull);
    expect(tcpTarget(profile([{...outbound('vless'), 'detour': 'chain'}])), isNull);
    expect(tcpTarget(profile([{...outbound('shadowsocks'), 'network': 'udp'}])), isNull);
    expect(tcpTarget(profile([{...outbound('vless'), 'server_port': 0}])), isNull);
    expect(tcpTarget(profile([{...outbound('vless'), 'server': 'https://example.test'}])), isNull);
  });
}
