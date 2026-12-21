import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/saved_subscription.dart';
import 'package:tt_vpn/subscription_health.dart';
import 'package:tt_vpn/subscription_usage.dart';

void main() {
  final now = DateTime.utc(2026, 12, 16);
  final url = Uri.parse('https://unit.example/profile');
  List<SubscriptionWarning> check(SubscriptionUsage? usage) =>
      subscriptionWarnings(SavedSubscription(url, usage: usage), now);
  test('unknown, partial and unlimited quota do not trigger exhaustion', () {
    expect(check(null), isEmpty);
    expect(check(const SubscriptionUsage(total: 100, upload: 99)), isEmpty);
    expect(
        check(const SubscriptionUsage(
            total: 0, upload: 120, download: 3, expires: 0)),
        isEmpty);
  });
  test('90 percent and 72 hour boundaries, quota and expiry are independent',
      () {
    final t = now.millisecondsSinceEpoch ~/ 1000;
    expect(
        check(SubscriptionUsage(
            upload: 30, download: 59, total: 100, expires: t + 259201)),
        isEmpty);
    expect(
        check(SubscriptionUsage(
            upload: 30, download: 60, total: 100, expires: t + 259200)),
        [SubscriptionWarning.dueSoon, SubscriptionWarning.lowQuota]);
    expect(
        check(SubscriptionUsage(
            upload: 30, download: 70, total: 100, expires: t)),
        [SubscriptionWarning.expired, SubscriptionWarning.exhausted]);
  });
  test('an interrupted update remains visible until a later success', () {
    final source = SavedSubscription(url)
        .succeeded(now)
        .attempted(now.add(const Duration(hours: 1)));
    expect(
        subscriptionWarnings(source, now), [SubscriptionWarning.refreshFailed]);
    expect(
        subscriptionWarnings(
            source.succeeded(now.add(const Duration(hours: 2))), now),
        isEmpty);
  });
  test('retry ignores untouched sources, successes and older attempts', () {
    final fresh = SavedSubscription(url);
    expect(refreshUnfinished(fresh), isFalse);
    expect(refreshUnfinished(fresh.attempted(now)), isTrue);
    final done = fresh.attempted(now).succeeded(now);
    expect(refreshUnfinished(done), isFalse);
    expect(refreshUnfinished(done.attempted(now.subtract(const Duration(minutes: 1)))), isFalse);
    final interrupted = done.attempted(now.add(const Duration(seconds: 1)));
    expect(refreshUnfinished(SavedSubscription.fromJson(interrupted.toJson())), isTrue);
  });
}
