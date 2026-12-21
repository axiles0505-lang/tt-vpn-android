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

typedef _Download = ({String body, SubscriptionUsage? usage});

enum SubscriptionIssue { access, missing, rateLimited, unavailable }

/// Never carry a provider-controlled response, reason phrase or URL to the UI.
final class SubscriptionHttpException extends HttpException {
  const SubscriptionHttpException(this.issue) : super('Subscription request rejected');
  final SubscriptionIssue issue;
}

/// A subscription is a full list. Even a syntactically valid final line
/// cannot make a byte range or a truncated body authoritative.
int? _expectedSize(HttpClientResponse response) {
  final issue = switch (response.statusCode) {
    401 || 403 => SubscriptionIssue.access,
    404 || 410 => SubscriptionIssue.missing,
    429 => SubscriptionIssue.rateLimited,
    >= 500 && < 600 => SubscriptionIssue.unavailable,
    _ => null,
  };
  if (issue != null) throw SubscriptionHttpException(issue);
  if (response.statusCode != HttpStatus.ok ||
      response.headers[HttpHeaders.contentRangeHeader] != null) {
    throw const HttpException('Incomplete subscription');
  }
  final lengths = response.headers[HttpHeaders.contentLengthHeader];
  if (lengths == null) return null;
  final value = lengths.length == 1 ? lengths.single.trim() : '';
  final length = int.tryParse(value);
  if (length == null || !RegExp(r'^[0-9]+$').hasMatch(value)) {
    throw const HttpException('Invalid subscription size');
  }
  // With transparent gzip the declared length is for the wire bytes.
  // The actual decoded stream still has the same 1 MiB hard limit.
  if (response.compressionState == HttpClientResponseCompressionState.decompressed) {
    return null;
  }
  return length;
}

/// Fetch a bounded subscription response from the user-approved HTTPS origin.
/// No background refresh, redirect following, credential logging or auto-connect.
Future<_Download> _fetchSubscriptionBody(Uri uri, {Future<void>? cancelled}) async {
  validateSubscriptionUrl(uri.toString());
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 8);
  var finished = false;
  void checkOpen() {
    if (finished) throw const HttpException('Subscription read ended');
  }

  Future<_Download> read() async {
    final request = await client.getUrl(uri);
    checkOpen();
    request.followRedirects = false;
    request.headers.set(HttpHeaders.acceptHeader, 'application/json, text/plain, */*');
    final response = await request.close();
    checkOpen();
    final expected = _expectedSize(response);
    final bytes = <int>[];
    await for (final chunk in response) {
      checkOpen();
      if (bytes.length + chunk.length > 1024 * 1024) {
        throw const FormatException('Profile too large');
      }
      bytes.addAll(chunk);
    }
    checkOpen();
    if (expected != null && bytes.length != expected) {
      throw const HttpException('Incomplete subscription');
    }
    final headers = response.headers['subscription-userinfo'];
    final usage = SubscriptionUsage.parseHeader(headers?.length == 1 ? headers!.single : null);
    return (body: utf8.decode(bytes), usage: usage);
  }

  try {
    // Race the whole operation, including DNS and a stalled response body.
    // The losing future stays observed if the platform replies after close.
    final operation = Future.any<_Download>([
      read(),
      if (cancelled != null)
        cancelled.then<_Download>((_) => throw const HttpException('Cancelled')),
    ]);
    return await operation.timeout(const Duration(seconds: 25));
  } finally {
    finished = true;
    client.close(force: true);
  }
}

Future<String> fetchSubscriptionProfile(Uri uri) async =>
    validateLocalProfile((await _fetchSubscriptionBody(uri)).body);

Future<SubscriptionBatch> fetchSubscriptionBatch(Uri uri, {Future<void>? cancelled}) async {
  final response = await _fetchSubscriptionBody(uri, cancelled: cancelled);
  final batch = parseSubscriptionBatch(response.body);
  return SubscriptionBatch(batch.profiles, batch.skipped, usage: response.usage);
}
