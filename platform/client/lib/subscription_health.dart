import 'saved_subscription.dart';

/// Local interpretation of the last response, never an access decision.
enum SubscriptionWarning {
  expired,
  exhausted,
  dueSoon,
  lowQuota,
  refreshFailed
}

List<SubscriptionWarning> subscriptionWarnings(
    SavedSubscription source, DateTime now) {
  final warnings = <SubscriptionWarning>[];
  final expiry = source.usage?.expiry;
  final used = source.usage?.used;
  final total = source.usage?.total;
  if (expiry != null && !expiry.isAfter(now)) {
    warnings.add(SubscriptionWarning.expired);
  } else if (expiry != null &&
      expiry.difference(now) <= const Duration(days: 3)) {
    warnings.add(SubscriptionWarning.dueSoon);
  }
  if (total != null && total > 0 && used != null) {
    if (used >= total) {
      warnings.add(SubscriptionWarning.exhausted);
    } else if (used * 10 >= total * 9) {
      warnings.add(SubscriptionWarning.lowQuota);
    }
  }
  final attempt = source.lastAttempt;
  final success = source.lastSuccess;
  if (attempt != null && (success == null || attempt.isAfter(success))) {
    warnings.add(SubscriptionWarning.refreshFailed);
  }
  return warnings;
}
