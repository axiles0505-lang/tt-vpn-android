import 'dart:async';
import 'dart:convert';
import 'dart:io';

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

  // The demo bridge is unauthenticated loopback. Only accept the exact,
  // non-routable fixtures. Never turn arbitrary network text into a profile.
  static TrialPreview parse(String body, String? usage) {
    final expiry = SubscriptionUsage.parseHeader(usage)?.expiry;
    if (expiry == null || !expiry.isAfter(DateTime.now().toUtc())) {
      throw PairingFailure.denied;
    }
    const regions = {'ams': 'Нидерланды', 'fra': 'Германия'};
    final allowed = {
      for (final entry in regions.entries)
        'hy2://synthetic@${entry.key}.invalid:443#${Uri.encodeComponent(entry.value)}':
            entry.value,
    };
    final lines = body.split('\n');
    if (lines.length > allowed.length ||
        lines.toSet().length != lines.length ||
        !lines.every(allowed.containsKey)) {
      throw PairingFailure.invalid;
    }
    final profiles = <LocalProfile>[];
    for (final line in lines) {
      final profile = parseSubscriptionBatch(line).profiles.single;
      checkProfileSafety(profile.config);
      profiles.add(LocalProfile('TT Demo · ${allowed[line]}', profile.config));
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
