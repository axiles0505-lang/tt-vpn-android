import 'dart:convert';
import 'profile.dart';

class ClipboardProfile {
  final String config;
  final bool converted;
  final String label;
  const ClipboardProfile(this.config, this.converted, {this.label = 'Импорт JSON'});
}

Map<String, dynamic> _object(Object? value) {
  if (value is! Map<String, dynamic>) {
    throw const FormatException('Expected an object');
  }
  return value;
}

String _requiredString(Object? value) {
  if (value is! String || value.trim().isEmpty) {
    throw const FormatException('Missing required connection field');
  }
  return value;
}

/// Single-server test import, not an Xray routing translator.
/// Never log input or include it in error messages.
ClipboardProfile parseClipboardProfile(String input) {
  if (utf8.encode(input).length > 1024 * 1024) {
    throw const FormatException('Profile is too large');
  }
  final Object? decoded;
  try {
    decoded = jsonDecode(input.trim().replaceFirst(RegExp(r'^\uFEFF'), ''));
  } on FormatException {
    throw const FormatException('Invalid JSON');
  }
  final root = _object(decoded is List && decoded.length == 1
      ? decoded.single : decoded);
  final outbounds = root['outbounds'];
  if (outbounds is! List) throw const FormatException('Missing outbounds');
  if (!outbounds.any((e) => e is Map && e.containsKey('protocol'))) {
    return ClipboardProfile(validateLocalProfile(input), false);
  }
  final remote = outbounds.where((e) => e is Map &&
      !['freedom', 'blackhole', 'dns'].contains(e['protocol'])).toList();
  if (remote.length != 1) {
    throw const FormatException('Expected one remote server');
  }
  final outbound = _object(remote.single);
  if (outbound['protocol'] == 'vless') {
    return _convertVless(root, outbound);
  }
  if (outbound['protocol'] != 'hysteria') {
    throw const FormatException('Unsupported Xray protocol');
  }
  final settings = _object(outbound['settings']);
  final stream = _object(outbound['streamSettings']);
  final hysteria = _object(stream['hysteriaSettings']);
  final tls = _object(stream['tlsSettings']);
  if (settings['version'] != 2 || hysteria['version'] != 2 ||
      (stream['network'] ?? stream['method']) != 'hysteria' ||
      stream['security'] != 'tls' || tls['allowInsecure'] == true) {
    throw const FormatException('Unsupported Hysteria or TLS configuration');
  }
  // Reject options that could change authentication, TLS trust or wire format.
  const allowedTls = {'serverName', 'alpn', 'fingerprint', 'allowInsecure',
    'enableSessionResumption'};
  if (tls['enableSessionResumption'] != null &&
      tls['enableSessionResumption'] != false) {
    throw const FormatException('Additional TLS settings not supported');
  }
  if (tls.keys.any((key) => !allowedTls.contains(key))) {
    throw const FormatException('Additional TLS settings not supported');
  }
  const allowedStream = {'network', 'method', 'security', 'tlsSettings',
    'hysteriaSettings', 'finalmask'};
  // Xray's BBR-only QUIC tuning is not a wire-format extension.
  // Never discard packet masks, port hopping, or other unknown options.
  final quicOptions = <String, dynamic>{};
  if (stream.containsKey('finalmask')) {
    final mask = _object(stream['finalmask']);
    if (mask.keys.any((k) => k != 'quicParams')) {
      throw const FormatException('Unsupported QUIC options');
    }
    final quic = _object(mask['quicParams']);
    const allowed = {'debug', 'congestion', 'keepAlivePeriod',
      'disablePathMTUDiscovery'};
    if (quic.keys.any((k) => !allowed.contains(k)) ||
        (quic['congestion'] != null && quic['congestion'] != 'bbr') ||
        (quic['debug'] != null && quic['debug'] != false) ||
        (quic['keepAlivePeriod'] != null &&
          (quic['keepAlivePeriod'] is! int || quic['keepAlivePeriod'] < 0 || quic['keepAlivePeriod'] > 3600)) ||
        (quic['disablePathMTUDiscovery'] != null &&
          quic['disablePathMTUDiscovery'] is! bool)) {
      throw const FormatException('Unsupported QUIC options');
    }
    final keepAlive = quic['keepAlivePeriod'];
    if (keepAlive is int && keepAlive > 0) {
      quicOptions['keep_alive_period'] = '${keepAlive}s';
    }
    if (quic['disablePathMTUDiscovery'] is bool) {
      quicOptions['disable_path_mtu_discovery'] = quic['disablePathMTUDiscovery'];
    }
  }
  if (stream.keys.any((key) => !allowedStream.contains(key))) {
    throw const FormatException('Additional transport settings not supported');
  }
  if (outbound.containsKey('proxySettings') || outbound.containsKey('sendThrough') ||
      outbound.containsKey('mux') && _object(outbound['mux'])['enabled'] == true ||
      settings.keys.any((k) => !['version', 'address', 'port'].contains(k)) ||
      hysteria.keys.any((k) => !['version', 'auth', 'udpIdleTimeout'].contains(k))) {
    throw const FormatException('Additional proxy settings not supported');
  }
  final server = _requiredString(settings['address']);
  final port = settings['port'];
  if (port is! int || port < 1 || port > 65535) {
    throw const FormatException('Invalid server port');
  }
  final password = _requiredString(hysteria['auth']);
  final alpn = tls['alpn'];
  if (alpn != null && (alpn is! List || alpn.length != 1 || alpn.first != 'h3')) {
    throw const FormatException('Unsupported ALPN');
  }
  final sni = tls['serverName'] == null || tls['serverName'] == ''
      ? server : _requiredString(tls['serverName']);
  return _converted(root, {
    'type': 'hysteria2', 'tag': 'proxy', 'server': server,
    'server_port': port, 'password': password, ...quicOptions,
    'tls': {'enabled': true, 'server_name': sni, 'insecure': false, 'alpn': ['h3']},
  }, 'Hysteria 2');
}

ClipboardProfile _converted(Map<String, dynamic> root,
    Map<String, dynamic> proxy, String protocol) {
  final originalDns = root['dns'];
  final ipv4Only = originalDns is Map && originalDns['queryStrategy'] == 'UseIPv4';
  final config = {
    'log': {'level': 'warn'},
    'dns': {
      'servers': [
        {'type': 'local', 'tag': 'bootstrap'},
        {'type': 'https', 'tag': 'remote-dns', 'server': '1.1.1.1',
          'detour': 'proxy'}
      ],
      'final': 'remote-dns',
      if (ipv4Only) 'strategy': 'ipv4_only',
    },
    'inbounds': [
      {'type': 'tun', 'tag': 'tun-in',
        'address': ['172.19.0.1/30', 'fdfe:dcba:9876::1/126'],
        'auto_route': true, 'strict_route': true}
    ],
    'outbounds': [
      {...proxy, 'domain_resolver': ipv4Only
          ? {'server': 'bootstrap', 'strategy': 'ipv4_only'} : 'bootstrap'}
    ],
    'route': {
      'auto_detect_interface': true,
      'default_domain_resolver': 'bootstrap',
      'rules': [
        {'port': 53, 'action': 'hijack-dns'}
      ],
      'final': 'proxy',
    },
  };
  return ClipboardProfile(validateLocalProfile(jsonEncode(config)), true,
    label: root['remarks'] is String && (root['remarks'] as String).trim().isNotEmpty
      ? root['remarks'] as String : '$protocol · импорт Xray');
}


/// Only single-user TCP/REALITY, with conventional VLESS authentication.
/// Reject unsupported wire options rather than silently changing them.
ClipboardProfile _convertVless(Map<String, dynamic> root, Map<String, dynamic> outbound) {
  const outKeys = {'protocol', 'tag', 'settings', 'streamSettings', 'mux'};
  final settings = _object(outbound['settings']);
  final stream = _object(outbound['streamSettings']);
  const streamKeys = {'network', 'security', 'realitySettings', 'tcpSettings', 'rawSettings'};
  if (outbound.keys.any((k) => !outKeys.contains(k)) ||
      (outbound['mux'] != null && _object(outbound['mux'])['enabled'] != false) ||
      settings.keys.any((k) => k != 'vnext') ||
      stream.keys.any((k) => !streamKeys.contains(k)) ||
      !['tcp', 'raw'].contains(stream['network']) || stream['security'] != 'reality') {
    throw const FormatException('Unsupported VLESS settings');
  }
  for (final key in ['tcpSettings', 'rawSettings']) {
    if (stream[key] == null) continue;
    final tcp = _object(stream[key]);
    if (tcp.keys.any((k) => k != 'header') ||
        (tcp['header'] != null &&
          (_object(tcp['header']).length != 1 || _object(tcp['header'])['type'] != 'none'))) {
      throw const FormatException('Unsupported VLESS settings');
    }
  }
  final servers = settings['vnext'];
  if (servers is! List || servers.length != 1) {
    throw const FormatException('Expected one remote server');
  }
  final server = _object(servers.single);
  final users = server['users'];
  if (server.keys.any((k) => !['address', 'port', 'users'].contains(k)) ||
      users is! List || users.length != 1) {
    throw const FormatException('Unsupported VLESS settings');
  }
  final user = _object(users.single);
  if (user.keys.any((k) => !['id', 'encryption', 'flow', 'level', 'email'].contains(k)) ||
      (user['encryption'] ?? 'none') != 'none' ||
      !['', 'xtls-rprx-vision'].contains(user['flow'] ?? '')) {
    throw const FormatException('Unsupported VLESS settings');
  }
  final uuid = _requiredString(user['id']);
  if (!RegExp(r'^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}$').hasMatch(uuid)) {
    throw const FormatException('Unsupported VLESS settings');
  }
  final port = server['port'];
  if (port is! int || port < 1 || port > 65535) {
    throw const FormatException('Invalid server port');
  }
  final reality = _object(stream['realitySettings']);
  const keys = {'serverName', 'publicKey', 'password', 'shortId', 'fingerprint', 'show', 'spiderX'};
  if (reality.keys.any((k) => !keys.contains(k)) ||
      (reality['show'] != null && reality['show'] != false) ||
      (reality['publicKey'] != null && reality['password'] != null &&
        reality['publicKey'] != reality['password'])) {
    throw const FormatException('Unsupported REALITY settings');
  }
  final key = _requiredString(reality['password'] ?? reality['publicKey']);
  final shortId = reality['shortId'] ?? '';
  final fingerprint = reality['fingerprint'] ?? 'chrome';
  if (!RegExp(r'^[A-Za-z0-9_-]{43}$').hasMatch(key) ||
      shortId is! String || !RegExp(r'^(?:[0-9a-fA-F]{2}){0,8}$').hasMatch(shortId) ||
      !['chrome', 'firefox', 'edge', 'safari', 'ios', 'android', '360', 'qq', 'random', 'randomized'].contains(fingerprint)) {
    throw const FormatException('Unsupported REALITY settings');
  }
  return _converted(root, {
    'type': 'vless', 'tag': 'proxy',
    'server': _requiredString(server['address']), 'server_port': port,
    'uuid': uuid, if (user['flow'] == 'xtls-rprx-vision') 'flow': 'xtls-rprx-vision',
    'tls': {
      'enabled': true, 'server_name': _requiredString(reality['serverName']),
      'insecure': false,
      'utls': {'enabled': true, 'fingerprint': fingerprint},
      'reality': {'enabled': true, 'public_key': key, 'short_id': shortId},
    },
  }, 'VLESS / REALITY');
}
