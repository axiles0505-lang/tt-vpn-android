import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/subscription_batch.dart';
import 'package:tt_vpn/profile_library.dart';

const hy = 'hy2://synthetic-auth@vpn.example.test:443?sni=vpn.example.test#Test%20NL';
const vless = 'vless://00000000-0000-4000-8000-000000000001@vpn.example.test:443?security=reality&type=tcp&pbk=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA&sid=0123&fp=chrome&sni=example.test#Test%20DE';

void main() {
  test('plain and base64 subscriptions retain names and count skipped entries', () {
    final raw = '$hy\n$vless\nss://unsupported';
    for (final input in [raw, base64Encode(utf8.encode(raw))]) {
      final result = parseSubscriptionBatch(input);
      expect(result.profiles.map((p) => p.label), ['Test NL', 'Test DE']);
      expect(result.skipped, 1);
    }
  });
  test('rejects insecure, ambiguous and unknown share options', () {
    final result = parseSubscriptionBatch([
      hy.replaceFirst('sni=', 'insecure=1&sni='),
      hy.replaceFirst('sni=', 'sni=other.test&sni='),
      vless.replaceFirst('type=tcp', 'type=ws'),
    ].join('\n'));
    expect(result.profiles, isEmpty);
    expect(result.skipped, 3);
  });
  test('batch import deduplicates and preserves selected server', () {
    final profiles = parseSubscriptionBatch('$hy\n$vless').profiles;
    final library = ProfileLibrary();
    library.add(profiles.first.label, profiles.first.config);
    expect(library.addBatch(profiles.map((p) => LocalProfile(p.label, p.config))), 1);
    expect(library.items.length, 2);
    expect(library.selected?.label, 'Test NL');
  });
  test('JSON array of profiles is accepted', () {
    final profiles = parseSubscriptionBatch('$hy\n$vless').profiles;
    final result = parseSubscriptionBatch(jsonEncode(
      profiles.map((p) => jsonDecode(p.config)).toList()));
    expect(result.profiles.length, 2);
    expect(result.skipped, 0);
  });
}
