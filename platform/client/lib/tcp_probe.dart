import 'dart:convert';
import 'dart:io';
import 'profile_library.dart';

/// Measures TCP connection setup only. No proxy authentication or tunnel test.
class TcpTarget {
  final String host;
  final int port;
  const TcpTarget(this.host, this.port);
}

TcpTarget? tcpTarget(LocalProfile profile) {
  final Object? data;
  try { data = jsonDecode(profile.config); } catch (_) { return null; }
  if (data is! Map || data['outbounds'] is! List) return null;
  final endpoints = data['endpoints'];
  if (endpoints is List && endpoints.isNotEmpty) return null;
  final remote = (data['outbounds'] as List).where((o) =>
    o is Map && !['direct', 'block', 'dns'].contains(o['type'])).toList();
  if (remote.length != 1 || remote.single is! Map) return null;
  final outbound = remote.single as Map;
  if (!['vless', 'shadowsocks'].contains(outbound['type']) ||
      outbound['network'] == 'udp' || outbound['detour'] != null) return null;
  final host = outbound['server'];
  final port = outbound['server_port'];
  if (host is! String || host.isEmpty || host.length > 253 ||
      !RegExp(r'^[A-Za-z0-9.:-]+$').hasMatch(host) ||
      port is! int || port < 1 || port > 65535) return null;
  return TcpTarget(host, port);
}

Future<Duration?> tcpProbe(TcpTarget target, Duration timeout) async {
  final clock = Stopwatch()..start();
  Socket? socket;
  try {
    socket = await Socket.connect(target.host, target.port, timeout: timeout);
    return clock.elapsed;
  } catch (_) {
    return null;
  } finally {
    socket?.destroy();
    clock.stop();
  }
}
