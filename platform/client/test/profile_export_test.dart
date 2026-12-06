import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/profile_export.dart';
import 'package:tt_vpn/profile_library.dart';

void main() {
  test('server export retains labels and configurations, excluding account metadata', () {
    final lib = ProfileLibrary();
    final config = jsonEncode({'inbounds': [{'type': 'tun'}],
      'outbounds': [{'type': 'hysteria2', 'server': 'example.com', 'password': 'test-only'}]});
    lib.add('Example server', config);
    final raw = encodeLibraryExport(lib.items);
    final restored = decodeLibraryExport(raw)!;
    expect(restored.profiles.single.label, 'Example server');
    expect(restored.profiles.single.config, config);
    expect(jsonDecode(raw).keys, unorderedEquals(['format', 'version', 'items']));
    expect(decodeLibraryExport(config), isNull);
  });
  test('reject malformed export and unsupported version', () {
    for (final raw in [
      '{"format":"tt-vpn-servers","version":2,"items":[]}',
      '{"format":"tt-vpn-servers","version":1,"items":[{"label":"x","config":"{}"}]}',
    ]) {
      expect(() => decodeLibraryExport(raw), throwsFormatException);
    }
  });
}
