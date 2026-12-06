import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/appearance.dart';

void main() {
  test('theme storage restores known modes and defaults to original dark', () {
    for (final mode in ThemeMode.values) {
      expect(parseThemePreference(mode.name), mode);
    }
    expect(parseThemePreference(null), ThemeMode.dark);
    expect(parseThemePreference('invalid'), ThemeMode.dark);
  });
  test('themes have correct brightness and preserve the original dark palette', () {
    final dark = ttTheme(Brightness.dark);
    final light = ttTheme(Brightness.light);
    expect(dark.brightness, Brightness.dark);
    expect(light.brightness, Brightness.light);
    expect(dark.scaffoldBackgroundColor, const Color(0xff101114));
    expect(dark.cardTheme.color, const Color(0xff1b1d23));
    expect(light.cardTheme.color, Colors.white);
  });
}
