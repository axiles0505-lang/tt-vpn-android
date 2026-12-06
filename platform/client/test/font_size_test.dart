import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/appearance.dart';

void main() {
  test('font settings migrate and use bounded multipliers', () {
    expect(parseFontSize(null), AppFontSize.normal);
    expect(parseFontSize('invalid'), AppFontSize.normal);
    for (final size in AppFontSize.values) {
      expect(parseFontSize(size.name), size);
      expect(fontMultiplier(size), inInclusiveRange(.9, 1.3));
    }
    expect(fontMultiplier(AppFontSize.normal), 1);
  });
}
