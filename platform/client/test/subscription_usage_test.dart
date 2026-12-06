import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/subscription_usage.dart';
import 'package:tt_vpn/saved_subscription.dart';

void main() {
  test('provider metadata uses actual totals and expiry, including unlimited', () {
    final usage = SubscriptionUsage.parseHeader('upload=12; download=34; total=0; expire=1800000000')!;
    expect(usage.used, 46);
    expect(usage.total, 0);
    expect(usage.expiry!.millisecondsSinceEpoch, 1800000000000);
    expect(SubscriptionUsage.fromJson(usage.toJson())!.used, 46);
    expect(SubscriptionUsage.parseHeader('download=10')!.used, isNull);
    expect(SubscriptionUsage.parseHeader('total=-1; expire=999999999999'), isNull);
    expect(SubscriptionUsage.parseHeader('total=12; total=99'), isNull);
    expect(SubscriptionUsage.parseHeader(null), isNull);
  });
  test('edit migrates legacy sources, preserves metadata for same URL only', () {
    final uri = Uri.parse('https://example.test/sub');
    final now = DateTime.utc(2026, 12, 7);
    final old = SavedSubscription.fromJson({'url': uri.toString(), 'autoRefresh': true});
    expect(old.refreshHours, 24);
    final source = old.succeeded(now, usage: const SubscriptionUsage(total: 100));
    final edited = source.edited(uri: uri, title: 'Test', hours: 1, autoRefresh: true);
    final restored = SavedSubscription.fromJson(edited.toJson());
    expect(restored.displayTitle, 'Test');
    expect(restored.usage!.total, 100);
    expect(restored.due(now.add(const Duration(minutes: 59))), false);
    expect(restored.due(now.add(const Duration(hours: 1))), true);
    final changed = restored.edited(uri: Uri.parse('https://other.example/sub'),
      title: 'Other', hours: 3, autoRefresh: true);
    expect(changed.lastAttempt, isNull);
    expect(changed.lastSuccess, isNull);
    expect(changed.usage, isNull);
    expect(changed.autoRefresh, false);
  });
}
