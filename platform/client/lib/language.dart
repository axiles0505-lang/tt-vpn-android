import 'package:flutter/foundation.dart';

enum AppLanguage { ru, en }

final appLanguage = ValueNotifier<AppLanguage>(AppLanguage.ru);

AppLanguage parseLanguage(Object? value) =>
    value == 'en' ? AppLanguage.en : AppLanguage.ru;

/// All visible strings are authored explicitly, never machine-translated at runtime.
String tt(String ru, String en) => appLanguage.value == AppLanguage.en ? en : ru;
