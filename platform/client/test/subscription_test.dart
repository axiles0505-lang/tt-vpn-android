import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/subscription.dart';

String fixture(String state, String? expiry) => jsonEncode({
  'schema_version': 1, 'state': state, 'expires_at': expiry,
  'server_time': '2026-12-06T00:00:00+00:00', 'can_renew': true,
});

void main() {
  test('expired accounts can still renew', () {
    final snapshot = SubscriptionSnapshot.parse(
        fixture('expired', '2026-12-05T00:00:00Z'));
    expect(snapshot.state, SubscriptionState.expired);
    expect(snapshot.canRenew, isTrue);
  });
  test('payment pending is not active', () {
    expect(SubscriptionSnapshot.parse(fixture('pending_activation',
        '2027-01-05T00:00:00Z')).state, SubscriptionState.pendingActivation);
  });
  test('reject inconsistent and unknown states', () {
    for (final text in [fixture('active', null), fixture('expired', '2027-01-05T00:00:00Z'),
        fixture('other', null), fixture('active', '2027-01-05T00:00:00')]) {
      expect(() => SubscriptionSnapshot.parse(text), throwsFormatException);
    }
  });
  test('refuse insecure or ambiguous API origins', () {
    for (final url in ['http://example.test', 'https://user@example.test',
        'https://example.test/path', 'https://example.test?x=1']) {
      expect(() => SubscriptionApi(Uri.parse(url)), throwsArgumentError);
    }
  });
}
