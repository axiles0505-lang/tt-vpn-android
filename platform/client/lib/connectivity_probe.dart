import 'dart:async';
import 'dart:convert';
import 'dart:io';

class ProbeResult {
  final String address;
  final Duration responseTime;
  const ProbeResult(this.address, this.responseTime);
}

/// Reachability evidence is time-limited, not continuous VPN protection.
const probeFreshnessWindow = Duration(minutes: 1);
bool isFreshProbe(Duration? age) =>
    age != null && !age.isNegative && age < probeFreshnessWindow;

/// UI-only distinction: do not infer a native disconnect from a failed probe.
bool hasFailedConnectedProbe({
  required bool connected,
  required bool probing,
  required ProbeResult? probe,
  required bool hasFailure,
}) => connected && !probing && probe == null && hasFailure;

String parsePublicAddress(String body) {
  final decoded = jsonDecode(body);
  final value = decoded is Map<String, dynamic> ? decoded['ip'] : null;
  if (value is! String || value.length > 45 ||
      !RegExp(r'^[0-9a-fA-F:.]+$').hasMatch(value)) {
    throw const FormatException('Invalid address response');
  }
  final address = InternetAddress.tryParse(value);
  if (address == null || address.isLoopback || address.isLinkLocal ||
      address.isMulticast || address.address == '0.0.0.0' || address.address == '::') {
    throw const FormatException('Invalid address response');
  }
  final bytes = address.rawAddress;
  // Do not display a LAN, carrier, or IPv4-mapped local address as public.
  final v4 = bytes.length == 4 ? bytes :
      bytes.take(10).every((b) => b == 0) && bytes[10] == 255 && bytes[11] == 255
      ? bytes.sublist(12) : null;
  if (v4 == null ? (bytes[0] & 0xfe) == 0xfc :
      v4[0] == 0 || v4[0] == 10 || v4[0] == 127 || v4[0] >= 224 ||
      (v4[0] == 100 && v4[1] >= 64 && v4[1] <= 127) ||
      (v4[0] == 169 && v4[1] == 254) ||
      (v4[0] == 172 && v4[1] >= 16 && v4[1] <= 31) ||
      (v4[0] == 192 && v4[1] == 168)) {
    throw const FormatException('Local address response');
  }
  return address.address;
}

/// Explicitly user-initiated test. No proxy override, credentials or telemetry.
/// An HTTPS result is not proof of tunnel routing, leak protection or bandwidth.
Future<ProbeResult> probeConnectivity() async {
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 6);
  final elapsed = Stopwatch()..start();
  try {
    return await (() async {
      final request = await client.getUrl(Uri.https('api64.ipify.org', '/', {'format': 'json'}));
      request.followRedirects = false;
      request.headers.set(HttpHeaders.acceptHeader, 'application/json');
      final response = await request.close();
      if (response.statusCode != 200) throw const HttpException('Probe failed');
      final bytes = <int>[];
      await for (final chunk in response) {
        if (bytes.length + chunk.length > 2048) {
          throw const FormatException('Response too large');
        }
        bytes.addAll(chunk);
      }
      final address = parsePublicAddress(utf8.decode(bytes));
      return ProbeResult(address, elapsed.elapsed);
    })().timeout(const Duration(seconds: 12));
  } finally {
    client.close(force: true);
    elapsed.stop();
  }
}

/// A bounded startup check: the native tunnel can be ready before DNS or
/// its first remote connection is ready. Stop retrying when the session changes.
Future<ProbeResult?> probeWithRetry({
  required bool Function() isCurrent,
  Future<ProbeResult> Function()? attempt,
  Future<void> Function(Duration)? wait,
}) async {
  final run = attempt ?? probeConnectivity;
  final pause = wait ?? (duration) => Future<void>.delayed(duration);
  for (var index = 0; index < 3; index++) {
    await pause(Duration(milliseconds: [600, 1000, 2000][index]));
    if (!isCurrent()) return null;
    try {
      final result = await run();
      return isCurrent() ? result : null;
    } catch (_) {
      if (!isCurrent()) return null;
      if (index == 2) throw const HttpException('Startup checks failed');
    }
  }
  return null;
}
