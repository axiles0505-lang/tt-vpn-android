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
Map<String, dynamic> realityExample() => {
  'remarks': 'Synthetic VLESS server',
  'outbounds': [
    {'protocol': 'vless', 'tag': 'proxy',
      'settings': {'vnext': [
        {'address': 'vpn.example.test', 'port': 443, 'users': [
          {'id': '00000000-0000-4000-8000-000000000001',
           'encryption': 'none', 'flow': 'xtls-rprx-vision'}
        ]}
      ]},
      'streamSettings': {'network': 'tcp', 'security': 'reality',
        'realitySettings': {
          'serverName': 'example.test', 'publicKey': 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA',
          'shortId': '01234567', 'fingerprint': 'chrome', 'show': false,
        },
        'tcpSettings': {'header': {'type': 'none'}},
      },
    },
    {'protocol': 'freedom'},
  ],
};

void main() {
  test('converts single TCP REALITY server without changing authentication', () {
    final data = realityExample();
    final parsed = parseClipboardProfile(jsonEncode(data));
    final config = jsonDecode(parsed.config);
    final proxy = config['outbounds'][0];
    expect(parsed.label, 'Synthetic VLESS server');
    expect(proxy['type'], 'vless');
    expect(proxy['uuid'], '00000000-0000-4000-8000-000000000001');
    expect(proxy['flow'], 'xtls-rprx-vision');
    expect(proxy['tls']['insecure'], false);
    expect(proxy['tls']['reality']['enabled'], true);
    expect(proxy['tls']['reality']['short_id'], '01234567');
    expect(config['route']['final'], 'proxy');
  });
  test('supports password alias and rejects unknown REALITY extensions', () {
    final data = realityExample();
    final settings = data['outbounds'][0]['streamSettings']['realitySettings'];
    settings['password'] = settings.remove('publicKey');
    expect(parseClipboardProfile(jsonEncode(data)).converted, true);
    settings['mldsa65Verify'] = 'unsupported';
    expect(() => parseClipboardProfile(jsonEncode(data)), throwsFormatException);
  });
  test('rejects unsupported VLESS flow and transport', () {
    final data = realityExample();
    data['outbounds'][0]['settings']['vnext'][0]['users'][0]['flow'] = 'unsupported';
    expect(() => parseClipboardProfile(jsonEncode(data)), throwsFormatException);
    final other = realityExample();
    other['outbounds'][0]['streamSettings']['network'] = 'ws';
    expect(() => parseClipboardProfile(jsonEncode(other)), throwsFormatException);
  });
  test('preserves imported server label', () {
    final data = example()..['remarks'] = '🇳🇱 Нидерланды #2';
    expect(parseClipboardProfile(jsonEncode(data)).label, data['remarks']);
  });
  test('accepts known Happ Hysteria 2 tuning and single-item JSON array', () {
    final x = example();
    final stream = x['outbounds'][0]['streamSettings'];
    stream['tlsSettings']['enableSessionResumption'] = false;
    stream['tlsSettings']['fingerprint'] = 'hellofirefox_120';
    stream['finalmask'] = {'quicParams': {
      'debug': false, 'congestion': 'bbr', 'keepAlivePeriod': 30,
      'disablePathMTUDiscovery': true,
    }};
    x['dns'] = {'queryStrategy': 'UseIPv4'};
    final parsed = parseClipboardProfile(jsonEncode([x]));
    expect(parsed.converted, true);
    final config = jsonDecode(parsed.config);
    expect(config['outbounds'][0]['tls']['insecure'], false);
    expect(config['outbounds'][0]['keep_alive_period'], '30s');
    expect(config['outbounds'][0]['disable_path_mtu_discovery'], true);
    expect(config['dns']['strategy'], 'ipv4_only');
    expect(config['outbounds'][0]['domain_resolver']['strategy'], 'ipv4_only');
  });
  test('rejects unknown masks and non-BBR congestion', () {
    final x = example();
    final stream = x['outbounds'][0]['streamSettings'];
    stream['finalmask'] = {'udp': [{'type': 'unknown'}]};
    expect(() => parseClipboardProfile(jsonEncode(x)), throwsFormatException);
    stream['finalmask'] = {'quicParams': {'congestion': 'brutal'}};
    expect(() => parseClipboardProfile(jsonEncode(x)), throwsFormatException);
  });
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
