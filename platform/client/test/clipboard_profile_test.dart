import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/clipboard_profile.dart';

Map<String, dynamic> example() => {
  'outbounds': [
    {'protocol': 'hysteria', 'settings': {
      'version': 2, 'address': 'vpn.example.test', 'port': 443},
      'streamSettings': {
        'network': 'hysteria', 'security': 'tls',
        'hysteriaSettings': {'version': 2, 'auth': 'synthetic-only'},
        'tlsSettings': {'serverName': 'vpn.example.test', 'alpn': ['h3'],
          'allowInsecure': false},
      }
    },
    {'protocol': 'freedom'},
  ]
};
void main() {
  test('converts only the remote server and uses strict TLS and tunneled DNS', () {
    final parsed = parseClipboardProfile(jsonEncode(example()));
    expect(parsed.converted, true);
    final config = jsonDecode(parsed.config);
    final outbound = config['outbounds'][0];
    expect(outbound['type'], 'hysteria2');
    expect(outbound['password'], 'synthetic-only');
    expect(outbound['server_port'], 443);
    expect(outbound['tls']['insecure'], false);
    expect(outbound['tls']['server_name'], 'vpn.example.test');
    expect(config['route']['final'], 'proxy');
    expect(config['dns']['servers'][1]['detour'], 'proxy');
  });
  test('rejects disabled certificate verification and extra transport settings', () {
    final insecure = example();
    insecure['outbounds'][0]['streamSettings']['tlsSettings']['allowInsecure'] = true;
    expect(() => parseClipboardProfile(jsonEncode(insecure)), throwsFormatException);
    final extra = example();
    extra['outbounds'][0]['streamSettings']['finalMask'] = {'unsupported': true};
    expect(() => parseClipboardProfile(jsonEncode(extra)), throwsFormatException);
  });
  test('rejects ambiguous servers and unsupported protocols', () {
    final multiple = example();
    multiple['outbounds'].add(multiple['outbounds'][0]);
    expect(() => parseClipboardProfile(jsonEncode(multiple)), throwsFormatException);
    final unsupported = example();
    unsupported['outbounds'][0]['protocol'] = 'vless';
    expect(() => parseClipboardProfile(jsonEncode(unsupported)), throwsFormatException);
  });
}
