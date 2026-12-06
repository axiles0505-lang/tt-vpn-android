import 'dart:convert';
import 'dart:io';

enum RouteAction { proxy, direct, block }
enum RouteMatch { domain, cidr }

class CustomRule {
  final RouteMatch match;
  final RouteAction action;
  final String value;
  const CustomRule(this.match, this.action, this.value);
  Map<String, Object> toJson() => {'match': match.name, 'action': action.name, 'value': value};
  factory CustomRule.fromJson(Object? raw) {
    if (raw is! Map || raw['value'] is! String || raw['match'] is! String || raw['action'] is! String) {
      throw const FormatException('Invalid routing rule');
    }
    final rule = CustomRule(RouteMatch.values.byName(raw['match'] as String),
      RouteAction.values.byName(raw['action'] as String), (raw['value'] as String).trim().toLowerCase());
    final v = rule.value;
    if (rule.match == RouteMatch.domain) {
      if (v.length > 253 || !RegExp(r'^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$').hasMatch(v)) {
        throw const FormatException('Invalid domain');
      }
    } else {
      final parts = v.split('/');
      final address = parts.length == 2 ? InternetAddress.tryParse(parts[0]) : null;
      final bits = parts.length == 2 ? int.tryParse(parts[1]) : null;
      if (address == null || bits == null || bits < 1 ||
          bits > (address.type == InternetAddressType.IPv4 ? 32 : 128)) {
        throw const FormatException('Invalid CIDR');
      }
    }
    return rule;
  }
}

class ExtraNetwork {
  final List<CustomRule> rules;
  final bool socks, http;
  final int socksPort, httpPort;
  final String username, password;
  const ExtraNetwork({this.rules = const [], this.socks = false, this.http = false,
    this.socksPort = 10808, this.httpPort = 10809, this.username = '', this.password = ''});
  Map<String, Object> toJson() => {'rules': rules.map((r) => r.toJson()).toList(),
    'socks': socks, 'http': http, 'socksPort': socksPort, 'httpPort': httpPort,
    'username': username, 'password': password};
  factory ExtraNetwork.fromJson(Object? raw) {
    if (raw == null) return const ExtraNetwork();
    if (raw is! Map || raw['rules'] is! List || (raw['rules'] as List).length > 100 ||
        raw['socks'] is! bool || raw['http'] is! bool || raw['socksPort'] is! int ||
        raw['httpPort'] is! int || raw['username'] is! String || raw['password'] is! String) {
      throw const FormatException('Invalid extra network settings');
    }
    final x = ExtraNetwork(rules: (raw['rules'] as List).map(CustomRule.fromJson).toList(),
      socks: raw['socks'] as bool, http: raw['http'] as bool,
      socksPort: raw['socksPort'] as int, httpPort: raw['httpPort'] as int,
      username: raw['username'] as String, password: raw['password'] as String);
    if (x.socksPort < 1024 || x.socksPort > 65535 || x.httpPort < 1024 ||
        x.httpPort > 65535 || (x.socks && x.http && x.socksPort == x.httpPort) ||
        utf8.encode(x.username).length > 64 || utf8.encode(x.password).length > 128 ||
        RegExp(r'[\x00-\x1f\x7f]').hasMatch(x.username + x.password) ||
        ((x.socks || x.http) && (x.username.trim().isEmpty || x.password.length < 8))) {
      throw const FormatException('Invalid local proxy credentials or port');
    }
    return x;
  }
}

/// Explicit overrides on an ephemeral profile. Provider rules retain priority;
/// a DNS port is never redirected by the new rules. Local proxy listeners are
/// loopback-only, authenticated, and disabled by default.
String applyExtraNetwork(String profile, ExtraNetwork options) {
  final x = ExtraNetwork.fromJson(options.toJson());
  if (x.rules.isEmpty && !x.socks && !x.http) return profile;
  final data = jsonDecode(profile) as Map<String, dynamic>;
  final outbounds = data['outbounds'];
  final inbounds = data['inbounds'];
  final route = data['route'];
  if (outbounds is! List || inbounds is! List || route is! Map ||
      route['final'] is! String || (route['rules'] != null && route['rules'] is! List)) {
    throw const FormatException('Explicit profile routing required');
  }
  final tags = <Object?>{...outbounds.whereType<Map>().map((e) => e['tag']),
    ...inbounds.whereType<Map>().map((e) => e['tag'])};
  final endpoints = data['endpoints'];
  if (endpoints is List) tags.addAll(endpoints.whereType<Map>().map((e) => e['tag']));
  String unique(String prefix) {
    var tag = prefix; var n = 0;
    while (tags.contains(tag)) { tag = '$prefix-${++n}'; }
    tags.add(tag);
    return tag;
  }
  final finalTag = route['final'];
  final target = [...outbounds, if (endpoints is List) ...endpoints].whereType<Map>()
    .where((o) => o['tag'] == finalTag).toList();
  // Only a concrete VPN endpoint can be forced by an explicit Proxy rule.
  if ((x.rules.any((r) => r.action == RouteAction.proxy) || x.socks || x.http) &&
      (target.length != 1 || !['vless', 'hysteria2', 'shadowsocks', 'wireguard'].contains(target.single['type']))) {
    throw const FormatException('Proxy needs a concrete remote final outbound');
  }
  final rules = (route['rules'] as List?) ?? [];
  String? direct;
  for (final r in x.rules) {
    if (r.action == RouteAction.direct && direct == null) {
      direct = unique('tt-user-direct');
      outbounds.add({'type': 'direct', 'tag': direct});
    }
    final match = r.match == RouteMatch.domain ? {'domain_suffix': [r.value]} : {'ip_cidr': [r.value]};
    rules.add({'type': 'logical', 'mode': 'and',
      'rules': [match, {'port': [53, 853], 'invert': true}],
      'action': r.action == RouteAction.block ? 'reject' : 'route',
      if (r.action != RouteAction.block) 'outbound': r.action == RouteAction.direct ? direct : finalTag});
  }
  for (final (enabled, type, port) in [(x.socks, 'socks', x.socksPort), (x.http, 'http', x.httpPort)]) {
    if (!enabled) continue;
    final tag = unique('tt-local-$type');
    inbounds.add({'type': type, 'tag': tag, 'listen': '127.0.0.1',
      'listen_port': port, 'users': [{'username': x.username, 'password': x.password}]});
    // Route these opt-in local listeners to the concrete remote endpoint.
    rules.insert(0, {'inbound': [tag], 'action': 'route', 'outbound': finalTag});
  }
  route['rules'] = rules;
  return jsonEncode(data);
}
