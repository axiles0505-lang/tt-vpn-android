/// Provider-reported subscription totals, not local tunnel counters.
class SubscriptionUsage {
  final int? upload, download, total, expires;
  const SubscriptionUsage({this.upload, this.download, this.total, this.expires});
  int? get used => upload == null || download == null ? null : upload! + download!;
  DateTime? get expiry => expires == null || expires == 0 ? null :
    DateTime.fromMillisecondsSinceEpoch(expires! * 1000, isUtc: true);
  static int? _number(Object? v, int maximum) =>
    v is int && v >= 0 && v <= maximum ? v : null;
  static SubscriptionUsage? fromJson(Object? value) {
    if (value is! Map) return null;
    final result = SubscriptionUsage(
      upload: _number(value['upload'], 1000000000000000),
      download: _number(value['download'], 1000000000000000),
      total: _number(value['total'], 1000000000000000),
      expires: _number(value['expire'], 253402300799));
    return result.upload == null && result.download == null &&
      result.total == null && result.expires == null ? null : result;
  }
  static SubscriptionUsage? parseHeader(String? raw) {
    if (raw == null || raw.length > 1024) return null;
    final fields = <String, int>{};
    for (final part in raw.split(';')) {
      final pair = part.trim().split('=');
      if (pair.length != 2) continue;
      final key = pair.first.trim().toLowerCase();
      if (!['upload', 'download', 'total', 'expire'].contains(key)) continue;
      if (fields.containsKey(key)) return null;
      final number = int.tryParse(pair.last.trim());
      if (number != null) fields[key] = number;
    }
    return fromJson(fields);
  }
  Map<String, Object?> toJson() => {'upload': upload, 'download': download,
    'total': total, 'expire': expires};
}
