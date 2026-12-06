import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'profile.dart';
import 'subscription_batch.dart';
import 'subscription_usage.dart';

/// User-provided subscription address. Treat the full URI as a credential.
Uri validateSubscriptionUrl(String input) {
  final text = input.trim();
  if (text.length > 4096 || RegExp(r'[\x00-\x20\x7f]').hasMatch(text)) {
    throw const FormatException('Invalid subscription URL');
  }
  final uri = Uri.tryParse(text);
  if (uri == null || uri.scheme != 'https' || !uri.hasAuthority ||
      uri.host.isEmpty || uri.userInfo.isNotEmpty || uri.hasFragment ||
      uri.port != 443) {
    throw const FormatException('HTTPS subscription URL required');
  }
  return uri;
}

/// Fetch a bounded subscription response from the user-approved HTTPS origin.
/// No background refresh, redirect following, credential logging or auto-connect.
Future<({String body, SubscriptionUsage? usage})> _fetchSubscriptionBody(Uri uri) async {
  validateSubscriptionUrl(uri.toString());
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 8);
  try {
    return await (() async {
      final request = await client.getUrl(uri);
      request.followRedirects = false;
      request.headers.set(HttpHeaders.acceptHeader, 'application/json, text/plain, */*');
      final response = await request.close();
      if (response.statusCode != 200) throw const HttpException('Import failed');
      final bytes = <int>[];
      await for (final chunk in response) {
        if (bytes.length + chunk.length > 1024 * 1024) {
          throw const FormatException('Profile too large');
        }
        bytes.addAll(chunk);
      }
      final headers = response.headers['subscription-userinfo'];
      final usage = SubscriptionUsage.parseHeader(headers?.length == 1 ? headers!.single : null);
      return (body: utf8.decode(bytes), usage: usage);
    })().timeout(const Duration(seconds: 25));
  } finally {
    client.close(force: true);
  }
}

Future<String> fetchSubscriptionProfile(Uri uri) async =>
    validateLocalProfile((await _fetchSubscriptionBody(uri)).body);

Future<SubscriptionBatch> fetchSubscriptionBatch(Uri uri) async {
  final response = await _fetchSubscriptionBody(uri);
  final batch = parseSubscriptionBatch(response.body);
  return SubscriptionBatch(batch.profiles, batch.skipped, usage: response.usage);
}
