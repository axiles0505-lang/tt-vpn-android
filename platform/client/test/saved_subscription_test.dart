import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/saved_subscription.dart';

void main() {
  final uri = Uri.parse('https://example.test/sub/synthetic');
  final now = DateTime.utc(2026, 12, 6, 12);
  test('refresh is opt-in and limited to once per 24 hours after any attempt', () {
    final source = SavedSubscription(uri);
    expect(source.due(now), false);
    final enabled = source.withAutoRefresh(true);
    expect(enabled.due(now), true);
    final attempt = enabled.attempted(now);
    expect(attempt.due(now.add(const Duration(hours: 23, minutes: 59))), false);
    expect(attempt.due(now.add(const Duration(hours: 24))), true);
    expect(attempt.lastSuccess, isNull);
    expect(attempt.due(now.subtract(const Duration(hours: 1))), false);
    expect(attempt.withAutoRefresh(false).due(now.add(const Duration(days: 3))), false);
  });
  test('preserve last successful refresh on failure and round trip protected snapshot', () {
    final success = SavedSubscription(uri, autoRefresh: true).succeeded(now);
    final later = success.attempted(now.add(const Duration(days: 1)));
    final restored = SavedSubscription.fromJson(later.toJson());
    expect(restored.uri, uri);
    expect(restored.lastSuccess, now);
    expect(restored.lastAttempt, now.add(const Duration(days: 1)));
    expect(restored.autoRefresh, true);
  });
  test('reject invalid saved source, insecure URL and invalid refresh metadata', () {
    for (final data in [
      {'url': 'http://example.test/sub', 'autoRefresh': true},
      {'url': 'https://user:pass@example.test/sub', 'autoRefresh': true},
      {'url': 'https://example.test/sub', 'autoRefresh': 'true'},
      {'url': 'https://example.test/sub', 'autoRefresh': true, 'lastAttempt': 5},
    ]) {
      expect(() => SavedSubscription.fromJson(data), throwsFormatException);
    }
  });
}
