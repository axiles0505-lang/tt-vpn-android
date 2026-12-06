import 'dart:convert';

/// Structural preflight only. The native engine must separately validate it.
String validateLocalProfile(String text) {
  if (utf8.encode(text).length > 1024 * 1024) {
    throw const FormatException('Profile is too large');
  }
  final decoded = jsonDecode(text);
  if (decoded is! Map<String, dynamic>) {
    throw const FormatException('Expected a JSON object');
  }
  final inbounds = decoded['inbounds'];
  if (inbounds is! List ||
      !inbounds.any((e) => e is Map && e['type'] == 'tun')) {
    throw const FormatException('Expected a sing-box TUN profile');
  }
  // Do not accept a demo direct-only profile as a configured VPN service.
  final outbounds = decoded['outbounds'];
  final endpoints = decoded['endpoints'];
  const remoteTypes = {'shadowsocks', 'vless', 'hysteria2'};
  final hasRemote = (outbounds is List &&
      outbounds.any((e) => e is Map && remoteTypes.contains(e['type']))) ||
      (endpoints is List &&
      endpoints.any((e) => e is Map && e['type'] == 'wireguard'));
  if (!hasRemote) throw const FormatException('Remote profile required');
  return jsonEncode(decoded);
}
