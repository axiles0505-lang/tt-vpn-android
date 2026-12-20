// Alternate main for a disposable x86_64 QA package. Never part of lib/main.dart.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:tt_vpn/main.dart' as app;

const qaPackage = 'com.ttvpn.platform.renewalqa';
const _bridge = MethodChannel('com.ttvpn.platform/widget');

class LoopbackOnly extends HttpOverrides {
  LoopbackOnly(this.trust, this.port, {this.beforeFirstSource});
  final SecurityContext trust;
  final int port;
  final Future<void> Function()? beforeFirstSource;
  static final _diagnostic = Uri.https('api64.ipify.org', '/', {
    'format': 'json',
  });

  @override
  HttpClient createHttpClient(SecurityContext? context) {
    final client = super.createHttpClient(trust);
    client.findProxy = (_) => 'DIRECT';
    client.connectionFactory = (uri, proxy, proxyPort) async {
      // Preserve HTTPS validation and the client's 443-only URL policy.
      // Route the actual socket through one private adb reverse mapping.
      if (proxy != null ||
          proxyPort != null ||
          (uri != Uri.https('127.0.0.1', uri.path) && uri != _diagnostic)) {
        throw StateError('Unexpected QA destination');
      }
      if (uri.path == '/first') await beforeFirstSource?.call();
      // Even the diagnostic client gets a local IP socket. Do not resolve
      // the public hostname, consult a proxy or use system certificates.
      return SecureSocket.startConnect(
        InternetAddress.loopbackIPv4,
        port,
        context: trust,
      );
    };
    return client;
  }
}

void _check(bool ok) {
  if (!ok) throw StateError('QA snapshot mismatch');
}

// Compare parsed JSON, including group membership, without exposing values.
bool _same(dynamic a, dynamic b) {
  if (a is Map && b is Map) {
    return a.length == b.length &&
        a.keys.every((k) => b.containsKey(k) && _same(a[k], b[k]));
  }
  if (a is List && b is List) {
    return a.length == b.length &&
        a.asMap().keys.every((i) => _same(a[i], b[i]));
  }
  return a == b;
}

// The app has persisted the attempt, but cannot yet receive the response.
// Change one favorite through the other native reader. On the explicit retry,
// the app must have reloaded that exact snapshot, advancing only lastAttempt.
class RenewalConflict {
  RenewalConflict(Map initial) : _initial = jsonEncode(initial);
  final String _initial;
  String? _committed;

  Future<void> beforeFirstSource() async {
    final raw = await _bridge.invokeMethod<String>('qaLoad');
    final current = jsonDecode(raw!);
    final previous = jsonDecode(_committed ?? _initial);
    final source = previous['subscriptions'][0]['source'];
    final attempt = current['subscriptions'][0]['source']['lastAttempt'];
    _check(
      DateTime.parse(attempt).isAfter(DateTime.parse(source['lastAttempt'])),
    );
    source['lastAttempt'] = attempt;
    _check(_same(previous, current));
    if (_committed != null) return;

    final library = current['library'];
    _check(library['selected'] == 1 && library['items'][1]['favorite'] != true);
    library['items'][1]['favorite'] = true;
    final encoded = jsonEncode(current);
    _check(await _bridge.invokeMethod<bool>('qaSave', encoded) == true);
    _check(await _bridge.invokeMethod<String>('qaLoad') == encoded);
    _committed = encoded;
  }
}

Future<Map?> prepareStore(Map fixture) async {
  final seed = fixture['seed'];
  final phase = fixture['phase'];
  final raw = await _bridge.invokeMethod<String>('loadProfiles');
  if (phase == 'empty') {
    // Refuse to overwrite any existing library or re-seed after a failed read.
    _check(raw == null);
    final encoded = jsonEncode(seed);
    _check(await _bridge.invokeMethod<bool>('saveProfiles', encoded) == true);
    _check(await _bridge.invokeMethod<String>('loadProfiles') == encoded);
    return null;
  }
  final updated = switch (phase) {
    'background' => 0,
    'stopped' || 'offline' => 1,
    'complete' => 2,
    _ => throw StateError('Unknown QA phase'),
  };
  final saved = jsonDecode(raw!);
  final library = saved['library'];
  final items = library['items'] as List;
  final groups = saved['subscriptions'] as List;
  final original = seed['subscriptions'];
  _check(library['selected'] == seed['library']['selected']);
  final expected = List.of(seed['library']['items'] as List);
  if (phase != 'background') {
    expected[1] = {...expected[1] as Map, 'favorite': true};
  }
  _check(
    items.length == 3 + updated && _same(items.take(3).toList(), expected),
  );
  _check(groups.length == 3 && _same(groups[2], original[2]));
  if (updated == 0) _check(_same(groups[0], original[0]));
  for (var i = 0; i < 2; i++) {
    final source = groups[i]['source'];
    final previous = original[i]['source'];
    _check(
      source['url'] == previous['url'] &&
          source['autoRefresh'] == previous['autoRefresh'] &&
          source['title'] == previous['title'],
    );
    if (i == 1 || i < updated) {
      _check(
        source['lastAttempt'] != null &&
            source['lastAttempt'] != previous['lastAttempt'],
      );
    }
    if (i >= updated) {
      _check(
        _same(groups[i]['members'], original[i]['members']) &&
            _same(source['usage'], previous['usage']) &&
            source['lastSuccess'] == previous['lastSuccess'],
      );
    } else {
      _check(
        _same(groups[i]['members'], [3 + i]) &&
            items[3 + i]['label'] == ['Delta', 'Epsilon'][i] &&
            source['usage']['expire'] == fixture['terms'][i] &&
            source['lastSuccess'] != null &&
            source['lastSuccess'] != previous['lastSuccess'],
      );
    }
  }
  return saved as Map;
}

// Run only on a fresh synthetic fixture before the first normal app start.
Future<void> verifyReaders(Map seed) async {
  final original = jsonEncode(seed);
  final changed = jsonEncode({...seed, 'compact': seed['compact'] != true});
  Future<void> reject(String method, String value) async {
    try {
      await _bridge.invokeMethod<bool>(method, value);
    } on PlatformException catch (error) {
      if (error.code == 'profile_changed') return;
      rethrow;
    }
    throw StateError('Stale write accepted');
  }

  await reject('qaSave', changed);
  _check(await _bridge.invokeMethod<String>('qaLoad') == original);
  _check(await _bridge.invokeMethod<bool>('saveProfiles', changed) == true);
  await reject('qaSave', original);
  await reject('qaReset', original);
  _check(await _bridge.invokeMethod<String>('qaLoad') == changed);
  _check(await _bridge.invokeMethod<bool>('qaSave', original) == true);
  await reject('saveProfiles', changed);
  _check(await _bridge.invokeMethod<String>('loadProfiles') == original);
}

Future<Map> _fixture() async {
  final client = HttpClient();
  try {
    final request = await client.getUrl(Uri.https('127.0.0.1', '/fixture'));
    request.followRedirects = false;
    final response = await request.close();
    _check(
      response.statusCode == 200 &&
          response.contentLength > 0 &&
          response.contentLength <= 65536,
    );
    return jsonDecode(await utf8.decoder.bind(response).join()) as Map;
  } finally {
    client.close(force: true);
  }
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  var stage = 'identity';
  try {
    _check(
      Platform.isAndroid &&
          const String.fromEnvironment('TT_APP_ID') == qaPackage,
    );
    stage = 'TLS';
    final trust = SecurityContext(withTrustedRoots: false)
      ..setTrustedCertificatesBytes(
        base64Decode(const String.fromEnvironment('TT_QA_CERT')),
      );
    HttpOverrides.global = LoopbackOnly(trust, 38741);
    final fixture = await _fixture().timeout(const Duration(seconds: 10));
    stage = 'storage';
    final saved = await prepareStore(fixture);
    if (fixture['phase'] == 'empty') {
      stage = 'profile conflict';
      await verifyReaders(fixture['seed'] as Map);
    } else if (fixture['phase'] == 'background') {
      HttpOverrides.global = LoopbackOnly(
        trust,
        38741,
        beforeFirstSource: RenewalConflict(saved!).beforeFirstSource,
      );
    }
    app.main();
  } catch (_) {
    // Don't print native or HTTP exceptions, saved settings or fixture values.
    runApp(Text('QA failed: $stage', textDirection: TextDirection.ltr));
  }
}
