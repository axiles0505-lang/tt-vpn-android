import 'subscription_import.dart';

/// A saved subscription address is a credential. Never display or log it.
/// Store this record only inside the encrypted Android profile snapshot.
class SavedSubscription {
  final Uri uri;
  final bool autoRefresh;
  final DateTime? lastAttempt;
  final DateTime? lastSuccess;
  const SavedSubscription(this.uri, {this.autoRefresh = false,
    this.lastAttempt, this.lastSuccess});

  static const interval = Duration(hours: 24);
  bool due(DateTime now) => autoRefresh &&
    (lastAttempt == null || now.difference(lastAttempt!) >= interval);

  SavedSubscription attempted(DateTime now) => SavedSubscription(uri,
    autoRefresh: autoRefresh, lastAttempt: now, lastSuccess: lastSuccess);
  SavedSubscription succeeded(DateTime now) => SavedSubscription(uri,
    autoRefresh: autoRefresh, lastAttempt: lastAttempt ?? now, lastSuccess: now);
  SavedSubscription withAutoRefresh(bool value) => SavedSubscription(uri,
    autoRefresh: value, lastAttempt: lastAttempt, lastSuccess: lastSuccess);

  Map<String, Object?> toJson() => {
    'url': uri.toString(), 'autoRefresh': autoRefresh,
    'lastAttempt': lastAttempt?.toUtc().toIso8601String(),
    'lastSuccess': lastSuccess?.toUtc().toIso8601String(),
  };
  factory SavedSubscription.fromJson(Object? value) {
    if (value is! Map || value['url'] is! String || value['autoRefresh'] is! bool) {
      throw const FormatException('Invalid saved subscription');
    }
    DateTime? date(Object? value) {
      if (value == null) return null;
      if (value is! String) throw const FormatException('Invalid refresh date');
      return DateTime.parse(value).toUtc();
    }
    return SavedSubscription(validateSubscriptionUrl(value['url'] as String),
      autoRefresh: value['autoRefresh'] as bool,
      lastAttempt: date(value['lastAttempt']), lastSuccess: date(value['lastSuccess']));
  }
}
