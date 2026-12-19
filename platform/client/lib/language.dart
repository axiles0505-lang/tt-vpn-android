import 'package:flutter/foundation.dart';

enum AppLanguage { ru, en }

final appLanguage = ValueNotifier<AppLanguage>(AppLanguage.ru);

AppLanguage parseLanguage(Object? value) =>
    value == 'en' ? AppLanguage.en : AppLanguage.ru;

/// All visible strings are authored explicitly, never machine-translated at runtime.
String tt(String ru, String en) => appLanguage.value == AppLanguage.en ? en : ru;

String serverCount(int count) {
  final teen = count % 100 >= 11 && count % 100 <= 14;
  final noun = switch (count % 10) {
    1 when !teen => 'сервер',
    2 || 3 || 4 when !teen => 'сервера',
    _ => 'серверов',
  };
  return tt('$count $noun', count == 1 ? '1 server' : '$count servers');
}
