import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/smart_connect.dart';

void main() {
  const a = LocalProfile('A', '{}');
  const b = LocalProfile('B', '{}');
  const c = LocalProfile('C', '{}');
  final now = DateTime.utc(2026, 12, 6);
  test('unmeasured, stale and recently failed profiles are not recommended', () {
    final h = SmartConnectHistory();
    h.record(a, const Duration(milliseconds: 20), now: now.subtract(const Duration(minutes: 16)));
    h.record(b, const Duration(milliseconds: 50), now: now);
    h.record(b, null, now: now);
    expect(h.recommend([a,b,c], now: now), isNull);
  });
  test('success rate takes precedence over response time', () {
    final h = SmartConnectHistory();
    h.record(a, null, now: now);
    h.record(a, const Duration(milliseconds: 50), now: now);
    h.record(b, const Duration(milliseconds: 200), now: now);
    expect(h.recommend([a,b], now: now), b);
  });
  test('median breaks reliability ties and history can be reset', () {
    final h = SmartConnectHistory();
    for (final ms in [100, 120, 900]) {
      h.record(a, Duration(milliseconds: ms), now: now);
    }
    h.record(b, const Duration(milliseconds: 180), now: now);
    expect(h.median(a, now: now), const Duration(milliseconds: 120));
    expect(h.recommend([b,a], now: now), a);
    h.clear();
    expect(h.recommend([a,b], now: now), isNull);
  });
}
