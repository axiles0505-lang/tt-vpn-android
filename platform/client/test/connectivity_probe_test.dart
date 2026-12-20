import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/connectivity_probe.dart';

void main() {
  test('only a completed failure warns while the tunnel is connected', () {
    const success = ProbeResult('203.0.113.1', Duration(milliseconds: 250));
    expect(hasFailedConnectedProbe(connected: true, probing: false,
      probe: null, hasFailure: true), isTrue);
    expect(hasFailedConnectedProbe(connected: true, probing: true,
      probe: null, hasFailure: true), isFalse);
    expect(hasFailedConnectedProbe(connected: false, probing: false,
      probe: null, hasFailure: true), isFalse);
    expect(hasFailedConnectedProbe(connected: true, probing: false,
      probe: null, hasFailure: false), isFalse);
    expect(hasFailedConnectedProbe(connected: true, probing: false,
      probe: success, hasFailure: true), isFalse);
  });
  test('probe evidence expires at one minute and cannot be unknown or negative', () {
    expect(isFreshProbe(null), isFalse);
    expect(isFreshProbe(const Duration(milliseconds: -1)), isFalse);
    expect(isFreshProbe(Duration.zero), isTrue);
    expect(isFreshProbe(const Duration(milliseconds: 59999)), isTrue);
    expect(isFreshProbe(const Duration(minutes: 1)), isFalse);
    expect(isFreshProbe(const Duration(minutes: 10)), isFalse);
  });
  test('cancelled automatic check sends no further requests', () async {
    var foreground = true;
    var calls = 0;
    final result = await probeWithRetry(isCurrent: () => foreground,
      wait: (_) async { foreground = false; },
      attempt: () async { calls++; throw StateError('unexpected request'); });
    expect(result, isNull);
    expect(calls, 0);
  });
  test('parse IPv4 and IPv6', () {
    expect(parsePublicAddress('{"ip":"203.0.113.10"}'), '203.0.113.10');
    expect(parsePublicAddress('{"ip":"2001:db8::1"}'), '2001:db8::1');
  });
  test('reject malformed or non-routable probe responses', () {
    for (final value in ['{}', '[]', '{"ip":"bad.example"}',
      '{"ip":"127.0.0.1"}', '{"ip":"::1"}', '{"ip":"0.0.0.0"}',
      '{"ip":"10.1.1.1"}', '{"ip":"172.16.0.1"}', '{"ip":"192.168.10.1"}',
      '{"ip":"100.64.0.2"}', '{"ip":"fd00::1"}', '{"ip":"::ffff:127.0.0.1"}',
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
