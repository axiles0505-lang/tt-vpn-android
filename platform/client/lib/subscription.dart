import 'dart:convert';
import 'dart:io';
import 'dart:async';

enum SubscriptionState { none, expired, pendingActivation, active }

class SubscriptionSnapshot {
  final SubscriptionState state;
  final DateTime? expiresAt;
  final DateTime serverTime;
  final bool canRenew;
  const SubscriptionSnapshot(this.state, this.expiresAt, this.serverTime,
      this.canRenew);

  factory SubscriptionSnapshot.parse(String text) {
    final json = jsonDecode(text);
    if (json is! Map<String, dynamic> || json['schema_version'] != 1 ||
        json['can_renew'] is! bool) {
      throw const FormatException('Unsupported subscription response');
    }
    final state = switch (json['state']) {
      'none' => SubscriptionState.none,
      'expired' => SubscriptionState.expired,
      'pending_activation' => SubscriptionState.pendingActivation,
      'active' => SubscriptionState.active,
      _ => throw const FormatException('Unknown subscription state'),
    };
    DateTime timestamp(Object? value) {
      if (value is! String || !RegExp(r'(Z|[+-]\d\d:\d\d)$').hasMatch(value)) {
        throw const FormatException('Expected timestamp with timezone');
      }
      return DateTime.parse(value).toUtc();
    }
    final now = timestamp(json['server_time']);
    final expires = json['expires_at'] == null ? null : timestamp(json['expires_at']);
    if ((state == SubscriptionState.none) != (expires == null) ||
        (expires != null &&
            (state == SubscriptionState.expired) != !expires.isAfter(now))) {
      throw const FormatException('Inconsistent subscription dates');
    }
    return SubscriptionSnapshot(state, expires, now, json['can_renew'] as bool);
  }
}

/// Reads the account API without requiring a VPN engine or Telegram login.
/// No OS routing policies or kill switches are modified.
class SubscriptionApi {
  final Uri origin;
  SubscriptionApi(this.origin) {
    if (origin.scheme != 'https' || origin.host.isEmpty ||
        origin.userInfo.isNotEmpty || origin.hasQuery || origin.hasFragment ||
        (origin.path.isNotEmpty && origin.path != '/')) {
      throw ArgumentError('Expected configured HTTPS origin');
    }
  }

  Future<SubscriptionSnapshot> fetch(String token) async {
    if (token.isEmpty || token.length > 4096 ||
        !RegExp(r'^[A-Za-z0-9._~+/-]+=*$').hasMatch(token)) {
      throw ArgumentError('Invalid session');
    }
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 10);
    try {
      return await (() async {
        final request = await client.getUrl(origin.resolve('/v1/me/subscription'));
        request.followRedirects = false;
        request.headers.set(HttpHeaders.authorizationHeader, 'Bearer $token');
        request.headers.set(HttpHeaders.acceptHeader, 'application/json');
        final response = await request.close();
        if (response.statusCode == 401) throw const SubscriptionUnauthorized();
        if (response.statusCode != 200) throw const HttpException('Account unavailable');
        final bytes = <int>[];
        await for (final chunk in response) {
          if (bytes.length + chunk.length > 16384) {
            throw const FormatException('Account response too large');
          }
          bytes.addAll(chunk);
        }
        return SubscriptionSnapshot.parse(utf8.decode(bytes));
      })().timeout(const Duration(seconds: 20));
    } finally {
      client.close(force: true);
    }
  }
}

class SubscriptionUnauthorized implements Exception {
  const SubscriptionUnauthorized();
}
