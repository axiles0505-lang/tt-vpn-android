import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/connectivity_probe.dart';

void main() {
  test('parse IPv4 and IPv6', () {
    expect(parsePublicAddress('{"ip":"203.0.113.10"}'), '203.0.113.10');
    expect(parsePublicAddress('{"ip":"2001:db8::1"}'), '2001:db8::1');
  });
  test('reject malformed or non-routable probe responses', () {
    for (final value in ['{}', '[]', '{"ip":"bad.example"}',
      '{"ip":"127.0.0.1"}', '{"ip":"::1"}', '{"ip":"0.0.0.0"}',
      '{"ip":"fe80::1"}', '{"ip":"224.0.0.1"}']) {
      expect(() => parsePublicAddress(value), throwsFormatException);
    }
  });
}
