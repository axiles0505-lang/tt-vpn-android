import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/profile_safety.dart';
import 'package:tt_vpn/subscription_batch.dart';

void main() {
  final sample = parseSubscriptionBatch('hy2://test@demo.example:443')
      .profiles
      .single
      .config;
  test('standard generated profiles pass', () => checkProfileSafety(sample));
  test(
      'remote sources cannot activate a listener, admin interface or file logging',
      () {
    for (final change in [
      {
        'inbounds': [
          {'type': 'tun'},
          {'type': 'http'}
        ]
      },
      {
        'experimental': {
          'clash_api': {'external_controller': 'localhost'}
        }
      },
      {
        'log': {'output': 'private.log'}
      },
      {
        'services': [
          {'type': 'test'}
        ]
      },
      {
        'dns': {
          'servers': [
            {
              'tls': {'insecure': true}
            }
          ]
        }
      },
      {
        'certificate': {'key_path': 'local.pem'}
      },
      {
        'route': {'final': 'missing'}
      },
      {
        'outbounds': [
          {'type': 'direct', 'tag': 'proxy'},
          {'type': 'vless'}
        ]
      },
    ]) {
      final config = jsonDecode(sample) as Map<String, dynamic>;
      config.addAll(change);
      expect(
          () => checkProfileSafety(jsonEncode(config)), throwsFormatException);
    }
  });
  test('explicit remote default allows a separate direct route', () {
    final config = jsonDecode(sample) as Map<String, dynamic>;
    (config['outbounds'] as List).insert(0, {'type': 'direct', 'tag': 'lan'});
    checkProfileSafety(jsonEncode(config));
  });
}
