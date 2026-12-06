import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/qr_import.dart';

void main() {
  test('accepts validated HTTPS subscription without fetching', () {
    final result = parseQrImport(' https://example.com/sub/token ');
    expect(result.url?.host, 'example.com');
    expect(result.batch, isNull);
  });
  test('accepts supported Hysteria 2 profile', () {
    final result = parseQrImport('hy2://test-secret@example.com:443?sni=example.com#Test');
    expect(result.url, isNull);
    expect(result.batch?.profiles.length, 1);
  });
  test('rejects unsafe URLs and unsupported or oversized QR content', () {
    for (final raw in ['', 'http://example.com/sub', 'https://u:p@example.com/sub',
      'https://example.com:8443/sub', 'https://example.com/sub#fragment',
      'javascript:alert(1)', 'happ://crypt/unsupported', List.filled(8193, 'a').join()]) {
      expect(() => parseQrImport(raw), throwsFormatException);
    }
  });
}
