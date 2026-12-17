import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/recovery_policy.dart';

void main() {
  const recoverable = 'The native core did not establish the Android VPN tunnel.';
  test('retries require an explicit session and are bounded', () {
    final policy = RecoveryPolicy();
    expect(policy.nextDelay(recoverable), isNull);
    policy.arm();
    for (final seconds in [2, 5, 10]) {
      expect(policy.nextDelay(recoverable), Duration(seconds: seconds));
      expect(policy.consume(), isTrue);
    }
    expect(policy.armed, isFalse);
    expect(policy.consume(), isFalse);
    expect(policy.nextDelay(recoverable), isNull);
  });
  test('revocation, unknown errors and manual stop never trigger recovery', () {
    final policy = RecoveryPolicy()..arm();
    for (final message in [
      null, 'Android revoked VPN permission.',
      'The VPN stopped, but a native resource reported a cleanup failure.',
      'Unknown error',
    ]) {
      expect(policy.nextDelay(message), isNull);
    }
    policy.cancel();
    expect(policy.nextDelay(recoverable), isNull);
    expect(policy.armed, isFalse);
    expect(policy.consume(), isFalse);
  });
}
