import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'clipboard_profile.dart';
import 'profile_library.dart';
import 'profile_safety.dart';
import 'subscription_batch.dart';
import 'subscription_usage.dart';

enum PairingFailure implements Exception {
  denied,
  unavailable,
  invalid,
  changed
}

class TrialPreview {
  final List<LocalProfile> profiles;
  final DateTime expiry;
  const TrialPreview._(this.profiles, this.expiry);

  static const _regions = {'ams': 'Нидерланды', 'fra': 'Германия'};
  static final _allowed = Map<String, String>.unmodifiable({
    for (final entry in _regions.entries)
      'hy2://synthetic@${entry.key}.invalid:443#${Uri.encodeComponent(entry.value)}':
          entry.value,
  });

  static ClipboardProfile _sample(String line) {
    final profile = parseSubscriptionBatch(line).profiles.single;
    // Match the distributed fixture exactly. The general-purpose share
    // parser has a public DNS fallback which does not belong in this demo.
    final config = jsonDecode(profile.config) as Map<String, dynamic>;
    config['dns'] = {
      'servers': [
        {'type': 'udp', 'tag': 'bootstrap', 'server': '127.0.0.1', 'server_port': 38744}
      ],
      'final': 'bootstrap',
    };
    final encoded = jsonEncode(config);
    checkProfileSafety(encoded);
    return ClipboardProfile(encoded, false, label: 'TT Demo · ${_allowed[line]}');
  }

  // Built-in, inert examples only. This path has no grant or subscription.
  static SubscriptionBatch offlineSample() =>
      SubscriptionBatch(_allowed.keys.map(_sample).toList(), 0);

  // Match exact canonical configurations, never a user-editable display name.
  // Also recognize examples from the previous pairing preview after a restore.
  static final _demoConfigs = <String>{
    for (final line in _allowed.keys) ...[
      _sample(line).config,
      parseSubscriptionBatch(line).profiles.single.config,
    ],
  };
  static bool isSample(String? config) =>
      config != null && config.contains('.invalid') && _demoConfigs.contains(config);

  // The demo bridge is unauthenticated loopback. Only accept the exact,
  // non-routable fixtures. Never turn arbitrary network text into a profile.
  static TrialPreview parse(String body, String? usage) {
    final expiry = SubscriptionUsage.parseHeader(usage)?.expiry;
    if (expiry == null || !expiry.isAfter(DateTime.now().toUtc())) {
      throw PairingFailure.denied;
    }
    final lines = body.split('\n');
    if (lines.length > _allowed.length ||
        lines.toSet().length != lines.length ||
        !lines.every(_allowed.containsKey)) {
      throw PairingFailure.invalid;
    }
    final profiles = <LocalProfile>[];
    for (final line in lines) {
      final profile = _sample(line);
      profiles.add(LocalProfile(profile.label, profile.config));
    }
    return TrialPreview._(List.unmodifiable(profiles), expiry);
  }

  bool matches(TrialPreview other) =>
      expiry == other.expiry &&
      profiles.length == other.profiles.length &&
      profiles
          .asMap()
          .entries
          .every((e) => e.value.config == other.profiles[e.key].config);
}

/// One dialog, one exchange. A session is never a saved subscription URL.
class TrialPairing {
  static const port = 38740;
  static bool validCode(String text) =>
      text.length == 35 && RegExp(r'^TT-[A-Za-z0-9_-]{32}$').hasMatch(text);
  final HttpClient _client = HttpClient()
    ..connectionTimeout = const Duration(seconds: 4)
    ..findProxy = (_) => 'DIRECT';
  String? _token;
  bool _closed = false;
  bool _used = false;

  void close() {
    if (_closed) return;
    _closed = true;
    _token = null;
    _client.close(force: true);
  }

  Future<({String body, String? usage})> _request({String? code}) async {
    if (_closed) throw PairingFailure.denied;
    final exchange = code != null;
    final uri = Uri.http(
        '127.0.0.1:$port', exchange ? '/v1/device/exchange' : '/v1/me/feed');
    final request = await _client.openUrl(exchange ? 'POST' : 'GET', uri);
    request.followRedirects = false;
    request.persistentConnection = false;
    if (code != null) {
      final bytes = utf8.encode(jsonEncode({'code': code}));
      request.headers.contentType = ContentType.json;
      request.contentLength = bytes.length;
      request.add(bytes);
    } else {
      if (_token == null) throw PairingFailure.denied;
      request.headers.set(HttpHeaders.authorizationHeader, 'Bearer $_token');
    }
    final reply = await request.close();
    if (reply.statusCode == 401 || reply.statusCode == 403)
      throw PairingFailure.denied;
    if (reply.statusCode != 200) throw PairingFailure.unavailable;
    final limit = exchange ? 256 : 2048;
    if (reply.headers.contentType?.mimeType !=
            (exchange ? 'application/json' : 'text/plain') ||
        reply.contentLength > limit) throw PairingFailure.invalid;
    final bytes = <int>[];
    await for (final chunk in reply) {
      if (bytes.length + chunk.length > limit) throw PairingFailure.invalid;
      bytes.addAll(chunk);
    }
    if (_closed) throw PairingFailure.denied;
    return (
      body: utf8.decode(bytes),
      usage: reply.headers.value('subscription-userinfo')
    );
  }

  Future<TrialPreview> open(String input) async {
    if (_used || !validCode(input)) throw PairingFailure.denied;
    _used = true;
    try {
      final result = await _request(code: input.substring(3))
          .timeout(const Duration(seconds: 8));
      final data = jsonDecode(result.body);
      if (_closed ||
          data is! Map ||
          data.length != 1 ||
          data['token'] is! String ||
          !RegExp(r'^[A-Za-z0-9_-]{43}$').hasMatch(data['token'] as String)) {
        throw PairingFailure.invalid;
      }
      _token = data['token'] as String;
      return await _read();
    } catch (_) {
      close();
      rethrow;
    }
  }

  Future<TrialPreview> _read() async {
    final result = await _request().timeout(const Duration(seconds: 8));
    return TrialPreview.parse(result.body, result.usage);
  }

  Future<void> confirm(TrialPreview shown) async {
    try {
      if (!shown.matches(await _read())) throw PairingFailure.changed;
    } finally {
      close();
    }
  }
}
