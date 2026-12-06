import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/profile.dart';

void main() {
  test('reject malformed and direct-only profiles', () {
    for (final value in ['x', '[]', '{}',
        '{"inbounds":[{"type":"tun"}],"outbounds":[{"type":"direct"}]}']) {
      expect(() => validateLocalProfile(value), throwsFormatException);
    }
  });
  test('accept structural candidate for subsequent native validation', () {
    const value = '{"inbounds":[{"type":"tun"}],"outbounds":[{"type":"hysteria2"}]}';
    expect(validateLocalProfile(value), value);
  });
  test('reject excessive input', () {
    expect(() => validateLocalProfile(List.filled(1024 * 1024 + 1, 'a').join()),
        throwsFormatException);
  });
}
