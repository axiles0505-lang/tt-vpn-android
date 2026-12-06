import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/connectivity_probe.dart';

void main() {
  test('parse IPv4 and IPv6', () {
    expect(parsePublicAddress('{"ip":"203.0.113.10"}'), '203.0.113.10');
    expect(parsePublicAddress('{"ip":"2001:db8::1"}'), '2001:db8::1');
  });
  test('reject malformed or non-routable probe responses', () {
    for (final value in ['{}', '[]', '{"ip":"bad.example"}',
      '{"ip":"127.0.0.1"}', '{"ip":"::1"}', '{"ip":"0.0.0.0"}',
      '{"ip":"fe80::1"}', '{"ip":"224.0.0.1"}']) {
      expect(() => parsePublicAddress(value), throwsFormatException);
    }
  });

  test('startup retry succeeds on second attempt', () async {
    var attempts = 0;
    final result = await probeWithRetry(
      isCurrent: () => true,
      wait: (_) async {},
      attempt: () async {
        if (++attempts == 1) throw StateError('not ready');
        return const ProbeResult('203.0.113.1', Duration(milliseconds: 250));
      });
    expect(attempts, 2);
    expect(result?.address, '203.0.113.1');
  });
  test('startup retry is bounded and ignores disconnected sessions', () async {
    var attempts = 0;
    await expectLater(probeWithRetry(isCurrent: () => true,
      wait: (_) async {}, attempt: () async {
        attempts++;
        throw StateError('not ready');
      }), throwsA(isA<Exception>()));
    expect(attempts, 3);
    var connected = true;
    final cancelled = await probeWithRetry(isCurrent: () => connected,
      wait: (_) async {}, attempt: () async {
        connected = false;
        return const ProbeResult('203.0.113.1', Duration.zero);
      });
    expect(cancelled, isNull);
  });
}
