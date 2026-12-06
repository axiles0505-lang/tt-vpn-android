import 'package:flutter/material.dart';

enum AppFontSize { small, normal, large, extraLarge }
final appFontSize = ValueNotifier<AppFontSize>(AppFontSize.normal);
AppFontSize parseFontSize(Object? value) => AppFontSize.values.firstWhere(
  (size) => size.name == value, orElse: () => AppFontSize.normal);
double fontMultiplier(AppFontSize size) => switch (size) {
  AppFontSize.small => .9, AppFontSize.normal => 1,
  AppFontSize.large => 1.15, AppFontSize.extraLarge => 1.3,
};

ThemeMode parseThemePreference(Object? value) => switch (value) {
  'light' => ThemeMode.light,
  'system' => ThemeMode.system,
  _ => ThemeMode.dark,
};

ThemeData ttTheme(Brightness brightness) {
  final dark = brightness == Brightness.dark;
  final scheme = ColorScheme.fromSeed(
    seedColor: const Color(0xffe53935), brightness: brightness);
  return ThemeData(useMaterial3: true, colorScheme: scheme,
    scaffoldBackgroundColor: dark ? const Color(0xff101114) : const Color(0xfff6f7f9),
    cardTheme: CardThemeData(color: dark ? const Color(0xff1b1d23) : Colors.white,
      elevation: 0, margin: EdgeInsets.zero),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: dark ? const Color(0xff17191e) : Colors.white,
      indicatorColor: dark ? const Color(0xff492224) : scheme.secondaryContainer),
  );
}
Color ttMuted(BuildContext context) => Theme.of(context).colorScheme.onSurfaceVariant;
Color ttAccent(BuildContext context) => Theme.of(context).brightness == Brightness.dark
  ? const Color(0xffe57373) : const Color(0xffa52a2a);
Color ttOutline(BuildContext context) => Theme.of(context).brightness == Brightness.dark
  ? const Color(0xff30323b) : const Color(0xffd9dce2);
Color ttPanel(BuildContext context) => Theme.of(context).brightness == Brightness.dark
  ? const Color(0xff1b1d23) : Colors.white;
