import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/subscription_import.dart';

void main() {
  test('accepts explicit HTTPS subscription URLs', () {
    final uri = validateSubscriptionUrl('https://example.test/sub/token?format=json');
    expect(uri.host, 'example.test');
    expect(uri.path, '/sub/token');
  });
  test('rejects insecure, malformed and ambiguous addresses', () {
    for (final text in [
      'http://example.test/sub', 'file:///tmp/profile', 'https://',
      'https://user:pass@example.test/sub', 'https://example.test/#secret',
      'https://example.test:8443/sub', 'https://example.test/a b',
      'https://example.test/\nabc', List.filled(4097, 'a').join(),
    ]) {
      expect(() => validateSubscriptionUrl(text), throwsFormatException);
    }
  });
}
