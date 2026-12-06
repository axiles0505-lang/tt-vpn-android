import 'language.dart';

/// Native status counters, not device-wide TrafficStats. All speeds are
/// derived from actual monotonic sample intervals, not a nominal polling rate.
class TrafficSample {
  final int session, uploaded, downloaded, monotonicMs;
  const TrafficSample(this.session, this.uploaded, this.downloaded, this.monotonicMs);
  factory TrafficSample.fromMap(Map<Object?, Object?> data) {
    final values = ['session','uploaded','downloaded','monotonicMs'].map((key) => data[key]).toList();
    if (values.any((value) => value is! int || value < 0)) {
      throw const FormatException('Invalid traffic counters');
    }
    return TrafficSample(values[0] as int, values[1] as int, values[2] as int, values[3] as int);
  }
}

class TrafficRate {
  final double uploadBytesPerSecond, downloadBytesPerSecond;
  const TrafficRate(this.uploadBytesPerSecond, this.downloadBytesPerSecond);
}

TrafficRate? trafficRate(TrafficSample? previous, TrafficSample current) {
  if (previous == null || previous.session != current.session) return null;
  final elapsed = current.monotonicMs - previous.monotonicMs;
  final up = current.uploaded - previous.uploaded;
  final down = current.downloaded - previous.downloaded;
  if (elapsed <= 0 || elapsed > 10000 || up < 0 || down < 0) return null;
  return TrafficRate(up * 1000 / elapsed, down * 1000 / elapsed);
}

String formatTraffic(num bytes) {
  final units = appLanguage.value == AppLanguage.en
      ? const ['B', 'KiB', 'MiB', 'GiB', 'TiB']
      : const ['Б', 'КиБ', 'МиБ', 'ГиБ', 'ТиБ'];
  var value = bytes.toDouble();
  var unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit++;
  }
  return '${value.toStringAsFixed(unit == 0 ? 0 : 1)} ${units[unit]}';
}
