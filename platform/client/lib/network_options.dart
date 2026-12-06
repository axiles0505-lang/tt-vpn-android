import 'dart:convert';

enum DnsPreference { profile, preferIpv4, preferIpv6, ipv4Only, ipv6Only }
enum QuicPmtu { profile, enabled, disabled }

/// Overrides never mutate the original profile or change authentication,
/// trust, DNS server addresses, package selectors or tunnel address families.
class NetworkOptions {
  final DnsPreference dns;
  final int? mtu;
  final int? quicKeepAlive;
  final QuicPmtu quicPmtu;
  const NetworkOptions({this.dns = DnsPreference.profile, this.mtu,
    this.quicKeepAlive, this.quicPmtu = QuicPmtu.profile});

  bool get isDefault => dns == DnsPreference.profile && mtu == null &&
      quicKeepAlive == null && quicPmtu == QuicPmtu.profile;

  Map<String, Object?> toJson() => {
    'dns': dns.name, 'mtu': mtu, 'quicKeepAlive': quicKeepAlive, 'quicPmtu': quicPmtu.name,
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
    return NetworkOptions(dns: dns, mtu: mtu as int?,
      quicKeepAlive: keepAlive as int?, quicPmtu: pmtu);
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
  return jsonEncode(data);
}
