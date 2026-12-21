import 'saved_subscription.dart';

/// Local interpretation of the last response, never an access decision.
enum SubscriptionWarning {
  expired,
  exhausted,
  dueSoon,
  lowQuota,
  refreshFailed
}

SubscriptionWarning? expiryWarning(SavedSubscription source, DateTime now) {
  final expiry = source.usage?.expiry;
  if (expiry == null) return null;
  if (!expiry.isAfter(now)) return SubscriptionWarning.expired;
  return expiry.difference(now) <= const Duration(days: 3)
      ? SubscriptionWarning.dueSoon
      : null;
}

/// Only retry a recorded attempt. Never include a new or never-started source.
bool refreshUnfinished(SavedSubscription source) {
  final attempt = source.lastAttempt;
  final success = source.lastSuccess;
  return attempt != null && (success == null || attempt.isAfter(success));
}

List<SubscriptionWarning> subscriptionWarnings(
    SavedSubscription source, DateTime now) {
  final warnings = <SubscriptionWarning>[];
  final deadline = expiryWarning(source, now);
  if (deadline != null) warnings.add(deadline);
  final used = source.usage?.used;
  final total = source.usage?.total;
  if (total != null && total > 0 && used != null) {
    if (used >= total) {
      warnings.add(SubscriptionWarning.exhausted);
    } else if (used * 10 >= total * 9) {
      warnings.add(SubscriptionWarning.lowQuota);
    }
  }
  if (refreshUnfinished(source)) {
    warnings.add(SubscriptionWarning.refreshFailed);
  }
  return warnings;
}
