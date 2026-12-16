import 'dart:convert';

/// Additional policy for externally supplied profiles. Run before the native
/// validator AND on the raw saved profile before applying local overrides.
/// Stored profiles remain readable for export, even when no longer startable.
void checkProfileSafety(String config) {
  final data = jsonDecode(config);
  if (data is! Map) throw const FormatException('Unsupported profile');
  final inputs = data['inbounds'];
  if (inputs is! List ||
      inputs.length != 1 ||
      inputs.single is! Map ||
      inputs.single['type'] != 'tun') {
    throw const FormatException('Only one VPN interface is allowed');
  }
  // An imported profile must not enable an admin API, extra services,
  // persistent logging or a writable cache. User-created local listeners
  // are separately configured, restricted to loopback and authenticated.
  if ((data['services'] != null &&
          (data['services'] is! List ||
              (data['services'] as List).isNotEmpty)) ||
      (data['experimental'] != null &&
          (data['experimental'] is! Map ||
              (data['experimental'] as Map).isNotEmpty)) ||
      (data['log'] is Map && data['log']['output'] != null)) {
    throw const FormatException('External services or files are not allowed');
  }
  void check(Object? node, int depth) {
    if (depth > 48) throw const FormatException('Too many nested options');
    if (node is Map) {
      if (node['insecure'] == true ||
          node['allowInsecure'] == true ||
          node.containsKey('certificate_path') ||
          node.containsKey('key_path') ||
          node.containsKey('client_key_path') ||
          node.containsKey('private_key_path')) {
        throw const FormatException('Unsafe trust or local file settings');
      }
      for (final item in node.values) {
        check(item, depth + 1);
      }
    } else if (node is List) {
      for (final item in node) {
        check(item, depth + 1);
      }
    }
  }

  check(data, 0);
  final route = data['route'];
  final targets = <Map>[
    if (data['outbounds'] is List)
      ...(data['outbounds'] as List).whereType<Map>(),
    if (data['endpoints'] is List)
      ...(data['endpoints'] as List).whereType<Map>(),
  ];
  final tag = route is Map ? route['final'] : null;
  final chosen = tag == null || tag == ''
      ? targets.take(1)
      : targets.where((e) => e['tag'] == tag);
  if (chosen.length != 1 || chosen.single['type'] == 'direct') {
    throw const FormatException('Expected an explicit remote default route');
  }
}
