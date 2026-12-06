import 'profile_library.dart';

/// Session-only observations. Response time is end-to-end HTTPS time,
/// not ping, bandwidth, or proof of the VPN egress address.
class ServerObservation {
  final DateTime at;
  final Duration? responseTime;
  const ServerObservation(this.at, this.responseTime);
}

class SmartConnectHistory {
  final Map<LocalProfile, List<ServerObservation>> _samples = {};
  static const freshness = Duration(minutes: 15);

  void record(LocalProfile profile, Duration? responseTime, {DateTime? now}) {
    final samples = _samples.putIfAbsent(profile, () => []);
    samples.add(ServerObservation(now ?? DateTime.now(), responseTime));
    if (samples.length > 5) samples.removeAt(0);
  }

  void clear() => _samples.clear();

  List<ServerObservation> recent(LocalProfile profile, DateTime now) =>
    (_samples[profile] ?? []).where((sample) {
      final age = now.difference(sample.at);
      return !age.isNegative && age <= freshness;
    }).toList();

  Duration? median(LocalProfile profile, {DateTime? now}) {
    final samples = recent(profile, now ?? DateTime.now());
    if (samples.isEmpty || samples.last.responseTime == null) return null;
    final times = samples.map((s) => s.responseTime).whereType<Duration>().toList()..sort();
    return times[times.length ~/ 2];
  }

  /// Prefer success rate, then the median successful response time.
  /// Never recommend untested, stale or most recently failed profiles.
  LocalProfile? recommend(List<LocalProfile> candidates, {DateTime? now}) {
    final time = now ?? DateTime.now();
    final valid = candidates.where((p) => median(p, now: time) != null).toList();
    double successRate(LocalProfile p) {
      final samples = recent(p, time);
      return samples.where((s) => s.responseTime != null).length / samples.length;
    }
    valid.sort((a, b) {
      final reliability = successRate(b).compareTo(successRate(a));
      if (reliability != 0) return reliability;
      return median(a, now: time)!.compareTo(median(b, now: time)!);
    });
    return valid.isEmpty ? null : valid.first;
  }
}
