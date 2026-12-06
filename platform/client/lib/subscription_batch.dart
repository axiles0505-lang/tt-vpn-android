import 'dart:convert';
import 'clipboard_profile.dart';
import 'subscription_usage.dart';

class SubscriptionBatch {
  final List<ClipboardProfile> profiles;
  final int skipped;
  final SubscriptionUsage? usage;
  const SubscriptionBatch(this.profiles, this.skipped, {this.usage});
}

/// Supports plain JSON, arrays of full profiles, and newline-separated
/// share links (optionally Base64 wrapped). Never fetch links recursively.
SubscriptionBatch parseSubscriptionBatch(String input) {
  if (utf8.encode(input).length > 1024 * 1024) {
    throw const FormatException('Subscription too large');
  }
  var text = input.trim().replaceFirst(RegExp(r'^\uFEFF'), '');
  if (text.isEmpty) throw const FormatException('Empty subscription');
  if (!text.startsWith('{') && !text.startsWith('[') && !text.contains('://')) {
    try {
      text = utf8.decode(base64.decode(base64.normalize(text.replaceAll(RegExp(r'\s'), '')))).trim();
    } catch (_) {
      throw const FormatException('Unsupported subscription encoding');
    }
  }
  List<Object?> entries;
  if (text.startsWith('{') || text.startsWith('[')) {
    final Object? decoded;
    try { decoded = jsonDecode(text); }
    catch (_) { throw const FormatException('Invalid subscription JSON'); }
    entries = decoded is List ? decoded : [decoded];
  } else {
    entries = const LineSplitter().convert(text)
      .map((line) => line.trim()).where((line) => line.isNotEmpty).toList();
  }
  if (entries.isEmpty || entries.length > 200) {
    throw const FormatException('Unsupported subscription size');
  }
  final accepted = <ClipboardProfile>[];
  var skipped = 0;
  for (final entry in entries) {
    try {
      final profile = entry is String
        ? _shareProfile(entry)
        : parseClipboardProfile(jsonEncode(entry));
      accepted.add(profile);
    } catch (_) {
      skipped++;
    }
  }
  return SubscriptionBatch(List.unmodifiable(accepted), skipped);
}

ClipboardProfile _shareProfile(String line) {
  final uri = Uri.tryParse(line);
  if (uri == null || !uri.hasAuthority || uri.host.isEmpty ||
      uri.userInfo.isEmpty || !['', '/'].contains(uri.path) ||
      uri.port < 0 || uri.port > 65535 ||
      uri.queryParametersAll.values.any((values) => values.length != 1)) {
    throw const FormatException('Unsupported share link');
  }
  final query = uri.queryParameters;
  final auth = Uri.decodeComponent(uri.userInfo);
  final label = uri.fragment.isEmpty ? uri.host : Uri.decodeComponent(uri.fragment);
  final Map<String, dynamic> proxy;
  if (uri.scheme == 'vless') {
    const keys = {'type','security','sni','pbk','sid','fp','flow','encryption','headerType','spx'};
    if (query.keys.any((key) => !keys.contains(key)) ||
        query['security'] != 'reality' ||
        !['tcp','raw'].contains(query['type'] ?? 'tcp') ||
        (query['headerType'] ?? 'none') != 'none' || !uri.hasPort || uri.port == 0) {
      throw const FormatException('Unsupported VLESS share link');
    }
    proxy = {
      'protocol': 'vless', 'tag': 'proxy',
      'settings': {'vnext': [
        {'address': uri.host, 'port': uri.port, 'users': [
          {'id': auth, 'encryption': query['encryption'] ?? 'none', 'flow': query['flow'] ?? ''}
        ]}
      ]},
      'streamSettings': {
        'network': query['type'] ?? 'tcp', 'security': 'reality',
        'realitySettings': {
          'serverName': query['sni'], 'publicKey': query['pbk'],
          'shortId': query['sid'] ?? '', 'fingerprint': query['fp'] ?? 'chrome',
        },
      },
    };
  } else if (['hy2', 'hysteria2'].contains(uri.scheme)) {
    if (query.keys.any((key) => !['sni','insecure','alpn'].contains(key)) ||
        (query['insecure'] ?? '0') != '0' ||
        (query['alpn'] ?? 'h3') != 'h3' || (uri.hasPort && uri.port == 0)) {
      throw const FormatException('Unsupported Hysteria share link');
    }
    proxy = {
      'protocol': 'hysteria',
      'settings': {'address': uri.host, 'port': uri.hasPort ? uri.port : 443, 'version': 2},
      'streamSettings': {
        'network': 'hysteria', 'security': 'tls',
        'hysteriaSettings': {'version': 2, 'auth': auth},
        'tlsSettings': {'serverName': query['sni'] ?? uri.host, 'alpn': ['h3']},
      },
    };
  } else {
    throw const FormatException('Unsupported share link protocol');
  }
  return parseClipboardProfile(jsonEncode({
    'remarks': label,
    'outbounds': [proxy],
  }));
}
