import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/traffic_stats.dart';

void main() {
  test('derive rates from monotonic elapsed milliseconds', () {
    final rate = trafficRate(const TrafficSample(1, 100, 200, 1000),
      const TrafficSample(1, 1100, 3200, 3000))!;
    expect(rate.uploadBytesPerSecond, 500);
    expect(rate.downloadBytesPerSecond, 1500);
  });
  test('new session, reset, stale and duplicate samples cannot produce a speed', () {
    const initial = TrafficSample(1, 100, 200, 1000);
    for (final sample in [
      const TrafficSample(2, 200, 300, 2000),
      const TrafficSample(1, 50, 300, 2000),
      const TrafficSample(1, 200, 300, 1000),
      const TrafficSample(1, 200, 300, 15000),
    ]) {
      expect(trafficRate(initial, sample), isNull);
    }
    expect(trafficRate(null, initial), isNull);
  });
  test('zero is valid, negative and missing counters are rejected', () {
    final sample = TrafficSample.fromMap({'session': 1, 'uploaded': 0, 'downloaded': 0, 'monotonicMs': 0});
    expect(sample.uploaded, 0);
    expect(() => TrafficSample.fromMap({'session': 1, 'uploaded': -1, 'downloaded': 0, 'monotonicMs': 0}), throwsFormatException);
    expect(() => TrafficSample.fromMap({}), throwsFormatException);
    expect(formatTraffic(1024), '1.0 КиБ');
  });
}
