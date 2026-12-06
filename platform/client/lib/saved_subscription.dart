import 'subscription_import.dart';
import 'subscription_usage.dart';

/// Subscription URLs remain private, inside the encrypted Android snapshot.
class SavedSubscription {
  final Uri uri;
  final bool autoRefresh;
  final DateTime? lastAttempt;
  final DateTime? lastSuccess;
  final String title;
  final int refreshHours;
  final SubscriptionUsage? usage;
  static const supportedHours = [1, 3, 6, 12, 24, 48];
  const SavedSubscription(this.uri, {this.autoRefresh = false,
    this.lastAttempt, this.lastSuccess, this.title = '', this.refreshHours = 24, this.usage});

  static const interval = Duration(hours: 24);
  String get displayTitle => title.isEmpty ? uri.host : title;
  bool due(DateTime now) => autoRefresh &&
    (lastAttempt == null || now.difference(lastAttempt!) >= Duration(hours: refreshHours));

  SavedSubscription attempted(DateTime now) => SavedSubscription(uri,
    autoRefresh: autoRefresh, lastAttempt: now, lastSuccess: lastSuccess,
    title: title, refreshHours: refreshHours, usage: usage);
  SavedSubscription succeeded(DateTime now, {SubscriptionUsage? usage}) => SavedSubscription(uri,
    autoRefresh: autoRefresh, lastAttempt: lastAttempt ?? now, lastSuccess: now,
    title: title, refreshHours: refreshHours, usage: usage);
  SavedSubscription withAutoRefresh(bool value) => SavedSubscription(uri,
    autoRefresh: value, lastAttempt: lastAttempt, lastSuccess: lastSuccess,
    title: title, refreshHours: refreshHours, usage: usage);

  SavedSubscription edited({required Uri uri, required String title, required int hours,
      required bool autoRefresh}) {
    final clean = title.trim();
    if (clean.runes.length > 60 || clean.runes.any((r) => r < 32 || r == 127) ||
        !supportedHours.contains(hours)) throw const FormatException('Invalid subscription settings');
    final validated = validateSubscriptionUrl(uri.toString());
    final same = validated == this.uri;
    return SavedSubscription(validated, title: clean, refreshHours: hours,
      autoRefresh: same && autoRefresh, lastAttempt: same ? lastAttempt : null,
      lastSuccess: same ? lastSuccess : null, usage: same ? usage : null);
  }

  Map<String, Object?> toJson() => {
    'url': uri.toString(), 'autoRefresh': autoRefresh,
    'title': title, 'refreshHours': refreshHours, 'usage': usage?.toJson(),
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
    final title = value['title'] ?? '';
    final hours = value['refreshHours'] ?? 24;
    if (title is! String || title.runes.length > 60 ||
        title.runes.any((r) => r < 32 || r == 127) || hours is! int ||
        !supportedHours.contains(hours)) throw const FormatException('Invalid subscription settings');
    return SavedSubscription(validateSubscriptionUrl(value['url'] as String),
      autoRefresh: value['autoRefresh'] as bool, title: title, refreshHours: hours,
      usage: SubscriptionUsage.fromJson(value['usage']),
      lastAttempt: date(value['lastAttempt']), lastSuccess: date(value['lastSuccess']));
  }
}
