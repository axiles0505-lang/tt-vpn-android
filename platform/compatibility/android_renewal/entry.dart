// Alternate main for a disposable x86_64 QA package. Never part of lib/main.dart.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:tt_vpn/main.dart' as app;
import 'package:tt_vpn/subscription_batch.dart';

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

const _splitPhases = {'returning', 'web_only', 'both_again', 'imported'};
const _livePhases = {'due', 'pending', 'renewed', ..._splitPhases};

// Check the previously saved profiles as well as both live feeds. Only the
// original group members can remain in the catalog while activation is pending.
void _checkLive(Map fixture, List items, List groups) {
  final phase = fixture['phase'];
  final activated = phase == 'renewed' || _splitPhases.contains(phase);
  final miniConfirmed = phase == 'both_again' || phase == 'imported';
  final webConfirmed = phase == 'web_only' || miniConfirmed;
  final renewed = fixture['renewed'] as List;
  final terms = fixture['terms'] as List;
  _check(renewed.length == (activated ? 2 : 0));
  if (activated) {
    _check(
      renewed[0] == terms[0] + (webConfirmed ? 179 : 89) * 86400 &&
          renewed[1] == terms[1] + (miniConfirmed ? 180 : 90) * 86400,
    );
  }
  const profiles = [
    ('delta', 'Delta'),
    ('epsilon', 'Epsilon'),
    ('ams', 'Нидерланды'),
    ('fra', 'Германия'),
    ('zeta', 'Zeta'),
  ];
  for (var i = 3; i < items.length; i++) {
    final (host, label) = profiles[i - 3];
    final expected = parseSubscriptionBatch(
      'hy2://synthetic@$host.invalid:443#${Uri.encodeComponent(label)}',
    ).profiles.single;
    _check(_same(items[i], {'label': label, 'config': expected.config}));
  }
  if (phase == 'imported') {
    final success = groups[3]['source']['lastSuccess'];
    _check(
      success is String &&
          DateTime.parse(success).millisecondsSinceEpoch >=
              (terms[1] + 89 * 86400) * 1000 &&
          _same(groups[3], {
            'members': [7],
            'source': {
              'url': 'https://127.0.0.1/new',
              'title': '',
              'autoRefresh': false,
              'refreshHours': 24,
              'lastAttempt': success,
              'lastSuccess': success,
              'usage': {
                'upload': 1,
                'download': 2,
                'total': 50,
                'expire': renewed[1],
              },
            },
          }),
    );
  }
  for (var i = 0; i < 2; i++) {
    final source = groups[i]['source'];
    final attempt = DateTime.parse(source['lastAttempt'])
        .millisecondsSinceEpoch;
    final success = DateTime.parse(source['lastSuccess'])
        .millisecondsSinceEpoch;
    final firstEnd = terms[0] * 1000;
    if (_splitPhases.contains(phase)) {
      // Round two starts on day 179. Before the Mini App is confirmed,
      // only its attempt can change. A reused response must not count.
      final roundTwo = (terms[1] + 89 * 86400) * 1000;
      final confirmed = i == 0 ? webConfirmed : miniConfirmed;
      _check(
        (attempt >= roundTwo) == webConfirmed &&
            (success >= roundTwo) == confirmed &&
            (success >= attempt) == (phase != 'web_only' || i == 0),
      );
    }
    _check(
      (phase == 'due' ? attempt < firstEnd : attempt > firstEnd) &&
          (activated ? success > firstEnd : success < firstEnd) &&
          _same(source['usage'], {
            'upload': activated ? null : 1,
            'download': activated ? null : 2,
            'total': activated ? null : 50,
            'expire': activated ? renewed[i] : terms[i],
          }),
    );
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
    'complete' || 'due' || 'pending' => 2,
    'renewed' || 'returning' || 'web_only' || 'both_again' || 'imported' => 4,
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
  final added = phase == 'imported' ? 1 : 0;
  _check(
    items.length == 3 + updated + added && _same(items.take(3).toList(), expected),
  );
  _check(groups.length == 3 + added && _same(groups[2], original[2]));
  if (_livePhases.contains(phase)) _checkLive(fixture, items, groups);
  if (updated == 0) _check(_same(groups[0], original[0]));
  for (var i = 0; i < 2; i++) {
    final source = groups[i]['source'];
    final previous = original[i]['source'];
    _check(
      source['url'] == previous['url'] &&
          source['autoRefresh'] == previous['autoRefresh'] &&
          source['refreshHours'] == previous['refreshHours'] &&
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
        _same(groups[i]['members'], [(updated == 4 ? 5 : 3) + i]) &&
            items[3 + i]['label'] == ['Delta', 'Epsilon'][i] &&
            (updated == 4 ||
                source['usage']['expire'] == fixture['terms'][i]) &&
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
    if (_livePhases.contains(fixture['phase'])) {
      // Only the app's subscription clock moves. Keep TLS, Android's clock
      // and the production entry point untouched.
      final days = _splitPhases.contains(fixture['phase']) ? 179 : 89;
      runApp(
        app.TTApp(now: () => DateTime.now().toUtc().add(Duration(days: days))),
      );
    } else {
      app.main();
    }
  } catch (_) {
    // Don't print native or HTTP exceptions, saved settings or fixture values.
    runApp(Text('QA failed: $stage', textDirection: TextDirection.ltr));
  }
}
