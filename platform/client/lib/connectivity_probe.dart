import 'dart:async';
import 'dart:convert';
import 'dart:io';

class ProbeResult {
  final String address;
  final Duration responseTime;
  const ProbeResult(this.address, this.responseTime);
}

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
