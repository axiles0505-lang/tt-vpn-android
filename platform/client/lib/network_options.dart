import 'dart:convert';

enum DnsPreference { profile, preferIpv4, preferIpv6, ipv4Only, ipv6Only }
enum QuicPmtu { profile, enabled, disabled }
enum MuxPreference { profile, disabled, h2mux, smux, yamux }
enum UdpEncoding { profile, xudp, plain }
enum TlsFingerprint { profile, chrome, firefox, edge, safari, ios }
enum TlsFragmentation { profile, disabled, tcp, record }

/// Overrides never mutate the original profile or change authentication,
/// trust, DNS server addresses, package selectors or tunnel address families.
class NetworkOptions {
  final DnsPreference dns;
  final int? mtu;
  final int? quicKeepAlive;
  final QuicPmtu quicPmtu;
  final bool allowLan;
  final MuxPreference mux;
  final UdpEncoding udpEncoding;
  final int? tcpKeepAlive;
  final TlsFingerprint fingerprint;
  final TlsFragmentation tlsFragmentation;
  const NetworkOptions({this.dns = DnsPreference.profile, this.mtu,
    this.quicKeepAlive, this.quicPmtu = QuicPmtu.profile, this.allowLan = false,
    this.mux = MuxPreference.profile, this.udpEncoding = UdpEncoding.profile,
    this.tcpKeepAlive, this.fingerprint = TlsFingerprint.profile,
    this.tlsFragmentation = TlsFragmentation.profile});

  bool get isDefault => dns == DnsPreference.profile && mtu == null &&
      quicKeepAlive == null && quicPmtu == QuicPmtu.profile && !allowLan &&
      mux == MuxPreference.profile && udpEncoding == UdpEncoding.profile && tcpKeepAlive == null &&
      fingerprint == TlsFingerprint.profile && tlsFragmentation == TlsFragmentation.profile;

  Map<String, Object?> toJson() => {
    'dns': dns.name, 'mtu': mtu, 'quicKeepAlive': quicKeepAlive, 'quicPmtu': quicPmtu.name, 'allowLan': allowLan,
    'mux': mux.name, 'udpEncoding': udpEncoding.name, 'tcpKeepAlive': tcpKeepAlive,
    'fingerprint': fingerprint.name, 'tlsFragmentation': tlsFragmentation.name,
  };

  factory NetworkOptions.fromJson(Object? value) {
    if (value == null) return const NetworkOptions();
    if (value is! Map) throw const FormatException('Invalid network options');
    final dns = DnsPreference.values.byName(value['dns'] as String);
    final pmtu = QuicPmtu.values.byName(value['quicPmtu'] as String);
    final mtu = value['mtu'];
    final keepAlive = value['quicKeepAlive'];
    if (mtu != null && (mtu is! int || ![1280, 1360, 1400, 1500].contains(mtu))) {
      throw const FormatException('Invalid MTU override');
    }
    if (keepAlive != null && (keepAlive is! int || ![15, 30, 60].contains(keepAlive))) {
      throw const FormatException('Invalid QUIC interval');
    }
    final lan = value['allowLan'];
    if (lan != null && lan is! bool) throw const FormatException('Invalid LAN option');
    final mux = MuxPreference.values.byName((value['mux'] ?? 'profile') as String);
    final udp = UdpEncoding.values.byName((value['udpEncoding'] ?? 'profile') as String);
    final tcp = value['tcpKeepAlive'];
    if (tcp != null && (tcp is! int || ![30, 60, 120].contains(tcp))) {
      throw const FormatException('Invalid TCP keep-alive');
    }
    return NetworkOptions(dns: dns, mtu: mtu as int?,
      quicKeepAlive: keepAlive as int?, quicPmtu: pmtu, allowLan: lan == true,
      mux: mux, udpEncoding: udp, tcpKeepAlive: tcp as int?,
      fingerprint: TlsFingerprint.values.byName((value['fingerprint'] ?? 'profile') as String),
      tlsFragmentation: TlsFragmentation.values.byName((value['tlsFragmentation'] ?? 'profile') as String));
  }
}

String applyNetworkOptions(String profile, NetworkOptions options) {
  // Validate programmatic callers too, not just persisted data.
  NetworkOptions.fromJson(options.toJson());
  if (options.isDefault) return profile;
  final data = jsonDecode(profile) as Map<String, dynamic>;
  if (options.dns != DnsPreference.profile) {
    final dns = data['dns'];
    if (dns is! Map || dns['servers'] is! List || (dns['servers'] as List).isEmpty) {
      throw const FormatException('DNS options require an existing DNS configuration');
    }
    dns['strategy'] = switch (options.dns) {
      DnsPreference.preferIpv4 => 'prefer_ipv4',
      DnsPreference.preferIpv6 => 'prefer_ipv6',
      DnsPreference.ipv4Only => 'ipv4_only',
      DnsPreference.ipv6Only => 'ipv6_only',
      DnsPreference.profile => throw StateError('Unreachable'),
    };
  }
  if (options.mtu != null) {
    final inbounds = data['inbounds'];
    final tunnels = inbounds is List
      ? inbounds.whereType<Map>().where((x) => x['type'] == 'tun').toList() : <Map>[];
    if (tunnels.length != 1) throw const FormatException('Exactly one TUN required');
    tunnels.single['mtu'] = options.mtu;
  }
  // QUIC preferences affect Hysteria 2 only; VLESS and other protocols unchanged.
  if (options.quicKeepAlive != null || options.quicPmtu != QuicPmtu.profile) {
    final outbounds = data['outbounds'];
    if (outbounds is List) {
      for (final outbound in outbounds.whereType<Map>().where((o) => o['type'] == 'hysteria2')) {
        if (options.quicKeepAlive != null) outbound['keep_alive_period'] = '${options.quicKeepAlive}s';
        if (options.quicPmtu != QuicPmtu.profile) {
          outbound['disable_path_mtu_discovery'] = options.quicPmtu == QuicPmtu.disabled;
        }
      }
    }
  }
  _applyVlessOptions(data, options);
  _applyTlsOptions(data, options);
  if (options.allowLan) _addLanRule(data);
  return jsonEncode(data);
}

/// Explicit opt-in: private address ranges, no public IPs, no DNS rule
/// replacement. Earlier provider rules retain priority. Direct sockets are
/// managed by the VPN engine, not by broad Android route exclusions.
void _addLanRule(Map<String, dynamic> data) {
  final outbounds = data['outbounds'];
  final route = data['route'];
  if (outbounds is! List || route is! Map ||
      route['final'] is! String || (route['final'] as String).isEmpty ||
      (route['rules'] != null && route['rules'] is! List)) {
    throw const FormatException('LAN requires explicit outbound routing');
  }
  final tags = outbounds.whereType<Map>().map((o) => o['tag']).toSet();
  final endpoints = data['endpoints'];
  if (endpoints is List) tags.addAll(endpoints.whereType<Map>().map((o) => o['tag']));
  var tag = 'tt-lan-direct';
  var suffix = 0;
  while (tags.contains(tag)) { tag = 'tt-lan-direct-${++suffix}'; }
  outbounds.add({'type': 'direct', 'tag': tag});
  final rules = (route['rules'] as List?) ?? [];
  // Do not match conventional DNS/DoT ports or multicast/public addresses.
  // This is private-range access, not discovery or a guarantee of physical LAN.
  rules.add({
    'type': 'logical', 'mode': 'and',
    'rules': [
      {'ip_cidr': ['10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', 'fc00::/7']},
      {'port': [53, 853], 'invert': true},
    ],
    'action': 'route', 'outbound': tag,
  });
  route['rules'] = rules;
}


/// Do not silently rewrite Vision flow or equate Xray Mux with sing-box Mux.
/// Only raw TCP VLESS is edited. Hysteria 2 remains unchanged.
void _applyVlessOptions(Map<String, dynamic> data, NetworkOptions options) {
  if (options.mux == MuxPreference.profile &&
      options.udpEncoding == UdpEncoding.profile && options.tcpKeepAlive == null) return;
  final outbounds = data['outbounds'];
  if (outbounds is! List) return;
  for (final outbound in outbounds.whereType<Map>().where((o) => o['type'] == 'vless')) {
    if (outbound['transport'] != null) {
      final transport = outbound['transport'];
      if (transport is! Map || (transport['type'] ?? '') != '') continue;
    }
    final vision = (outbound['flow'] ?? '') != '';
    final enablingMux = options.mux != MuxPreference.profile && options.mux != MuxPreference.disabled;
    if (vision && (enablingMux || options.udpEncoding == UdpEncoding.plain)) {
      throw const FormatException('Vision requires compatible multiplex and UDP encoding');
    }
    if (options.mux == MuxPreference.disabled) {
      outbound['multiplex'] = {'enabled': false};
    } else if (enablingMux) {
      outbound['multiplex'] = {'enabled': true, 'protocol': options.mux.name};
    }
    if (options.udpEncoding != UdpEncoding.profile) {
      if (outbound['multiplex'] is Map && outbound['multiplex']['enabled'] == true) {
        throw const FormatException('UDP encoding is not used by sing-box multiplex');
      }
      outbound['packet_encoding'] = options.udpEncoding == UdpEncoding.xudp ? 'xudp' : '';
    }
    if (options.tcpKeepAlive != null) {
      outbound['disable_tcp_keep_alive'] = false;
      outbound['tcp_keep_alive'] = '${options.tcpKeepAlive}s';
    }
  }
}


/// Only edit established TLS-enabled raw TCP VLESS outbounds.
/// REALITY has a separate handshake implementation; do not claim that the
/// ordinary TLS fragment wrapper applies to it. Never alter trust or SNI.
void _applyTlsOptions(Map<String, dynamic> data, NetworkOptions options) {
  if (options.fingerprint == TlsFingerprint.profile &&
      options.tlsFragmentation == TlsFragmentation.profile) return;
  final outbounds = data['outbounds'];
  if (outbounds is! List) return;
  for (final outbound in outbounds.whereType<Map>().where((o) => o['type'] == 'vless')) {
    final transport = outbound['transport'];
    if (transport != null && (transport is! Map || (transport['type'] ?? '') != '')) continue;
    final tls = outbound['tls'];
    if (tls is! Map || tls['enabled'] != true) continue;
    final reality = tls['reality'] is Map && tls['reality']['enabled'] == true;
    final utls = tls['utls'];
    if (options.fingerprint != TlsFingerprint.profile && utls is Map && utls['enabled'] == true) {
      utls['fingerprint'] = options.fingerprint.name;
    }
    if (options.tlsFragmentation != TlsFragmentation.profile && !reality &&
        (tls['engine'] == null || tls['engine'] == '' || tls['engine'] == 'go')) {
      tls['fragment'] = options.tlsFragmentation == TlsFragmentation.tcp;
      tls['record_fragment'] = options.tlsFragmentation == TlsFragmentation.record;
    }
  }
}
