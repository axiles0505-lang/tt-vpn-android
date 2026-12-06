import 'package:flutter/material.dart';
import 'language.dart';
import 'appearance.dart';

/// Settings presentation only. Tunnel options are not written unless supported
/// by the native engine. Never expose imported credentials in this view.
class SettingsSections extends StatelessWidget {
  final ThemeMode themeMode;
  final ValueChanged<ThemeMode>? onTheme;
  final AppFontSize fontSize;
  final ValueChanged<AppFontSize>? onFontSize;
  final bool compact;
  final ValueChanged<bool> onCompact;
  final bool showAdvanced;
  final ValueChanged<bool> onAdvanced;
  final bool canReset;
  final VoidCallback onReset;
  final String? coreVersion;
  final String appVersion;
  final Widget? appRouting;
  final Widget? protection;
  final Widget? networkOptions;
  final ValueChanged<AppLanguage>? onLanguage;

  const SettingsSections({super.key, required this.compact,
    required this.onCompact, required this.showAdvanced,
    required this.onAdvanced, required this.canReset, required this.onReset,
    required this.coreVersion, this.appVersion = '0.12.0 DEV', this.appRouting,
    this.themeMode = ThemeMode.dark, this.onTheme, this.protection, this.networkOptions, this.onLanguage,
    this.fontSize = AppFontSize.normal, this.onFontSize});

  Widget _group(BuildContext context, String title, List<Widget> children) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Padding(padding: const EdgeInsets.fromLTRB(4, 18, 4, 8),
        child: Text(title, style: TextStyle(
          color: ttAccent(context), fontWeight: FontWeight.w700, fontSize: 13))),
      Card(child: Column(children: children)),
    ]);

  Widget _info(BuildContext context, String title, String detail, {IconData? icon}) => ListTile(
    leading: icon == null ? null : Icon(icon),
    title: Text(title), subtitle: Text(detail,
      style: TextStyle(color: ttMuted(context), fontSize: 12)),
    dense: true,
  );

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      _group(context, tt('ИНТЕРФЕЙС', 'INTERFACE'), [
        ListTile(leading: const Icon(Icons.language),
          title: Text(tt('Язык', 'Language')),
          trailing: DropdownButton<AppLanguage>(
            value: appLanguage.value,
            items: const [
              DropdownMenuItem(value: AppLanguage.ru, child: Text('Русский')),
              DropdownMenuItem(value: AppLanguage.en, child: Text('English')),
            ],
            onChanged: onLanguage == null ? null : (value) {
              if (value != null) onLanguage!(value);
            },
          )),
        ListTile(leading: const Icon(Icons.dark_mode_outlined),
          title: Text(tt('Тема оформления', 'Theme')),
          trailing: DropdownButton<ThemeMode>(
            value: themeMode,
            items: [
              DropdownMenuItem(value: ThemeMode.dark, child: Text(tt('Тёмная', 'Dark'))),
              DropdownMenuItem(value: ThemeMode.light, child: Text(tt('Светлая', 'Light'))),
              DropdownMenuItem(value: ThemeMode.system, child: Text(tt('Системная', 'System'))),
            ],
            onChanged: onTheme == null ? null : (value) {
              if (value != null) onTheme!(value);
            },
          )),
        ListTile(leading: const Icon(Icons.text_fields),
          title: Text(tt('Размер шрифта', 'Font size')),
          trailing: DropdownButton<AppFontSize>(value: fontSize,
            items: [
              DropdownMenuItem(value: AppFontSize.small, child: Text(tt('Маленький', 'Small'))),
              DropdownMenuItem(value: AppFontSize.normal, child: Text(tt('Обычный', 'Normal'))),
              DropdownMenuItem(value: AppFontSize.large, child: Text(tt('Крупный', 'Large'))),
              DropdownMenuItem(value: AppFontSize.extraLarge, child: Text(tt('Очень крупный', 'Extra large'))),
            ], onChanged: onFontSize == null ? null : (value) {
              if (value != null) onFontSize!(value);
            })),
        SwitchListTile(title: Text(tt('Компактный главный экран', 'Compact home screen')),
          subtitle: Text(tt('Уменьшить кнопку подключения и отступы', 'Reduce the connection button and spacing')),
          value: compact, onChanged: onCompact),
        SwitchListTile(title: Text(tt('Расширенные настройки', 'Advanced settings')),
          subtitle: Text(tt('Показывать технические параметры и ограничения', 'Show technical options and limitations')),
          value: showAdvanced, onChanged: onAdvanced),
      ]),
      _group(context, tt('НАСТРОЙКИ ТУННЕЛЯ', 'TUNNEL SETTINGS'), [
        if (appRouting != null) appRouting!,
        if (protection != null) protection!
        else _info(context, tt('Защита при обрыве', 'Connection loss protection'), tt('Системная защита для этой платформы ещё не подключена', 'System protection is not yet available on this platform'), icon: Icons.shield_outlined),
        if (showAdvanced) ...[
          if (networkOptions == null) _info(context, tt('Фрагментация / шумы', 'Fragmentation / noise'), tt('Параметры Xray не переносятся автоматически в sing-box', 'Xray settings are not automatically transferred to sing-box')),
          if (networkOptions == null) _info(context, 'Mux · TCP · XUDP', tt('Определяются профилем', 'Set by the profile')),
          if (networkOptions != null) networkOptions!
          else _info(context, tt('QUIC / тип IP / Inbounds', 'QUIC / IP type / Inbounds'), tt('Определяются профилем', 'Set by the profile')),
          _info(context, 'TUN', tt('Используется текущим движком; состояние зависит от VPN-службы', 'Used by the current core; status depends on the VPN service')),
        ],
      ]),
      _group(context, tt('ДОПОЛНИТЕЛЬНО', 'ADDITIONAL'), [
        if (showAdvanced) ...[
          if (networkOptions == null) _info(context, 'LAN', tt('Определяется профилем', 'Set by the profile')),
          _info(context, tt('Автозапуск', 'Automatic startup'), tt('Не реализован', 'Not implemented')),
          _info(context, tt('Статистика', 'Statistics'), tt('Статистика зависит от поддержки счётчиков текущим ядром', 'Statistics depend on the current core supporting counters')),
        ],
        ListTile(leading: Icon(Icons.delete_outline, color: ttAccent(context)),
          title: Text(tt('Сброс локальных профилей', 'Reset local profiles')),
          subtitle: Text(tt('Удаление локальных конфигураций и настроек', 'Delete local configurations and settings')),
          enabled: canReset, onTap: canReset ? onReset : null),
      ]),
      _group(context, tt('ИНФОРМАЦИЯ', 'INFORMATION'), [
        _info(context, 'TT VPN', tt('$appVersion · sing-box ${coreVersion ?? "не инициализирован"}', '$appVersion · sing-box ${coreVersion ?? "not initialized"}'),
          icon: Icons.info_outline),
        ExpansionTile(title: Text('FAQ'), children: [
          Padding(padding: EdgeInsets.all(16), child: Text(
            tt('Добавьте принадлежащий вам sing-box JSON и выберите профиль. '
            'Разрешите VPN при подключении. Запуск туннеля не гарантирует '
            'доступность сервера. Для проверки используйте диагностику сети. '
            'Ключи не отправляйте в чат.', 'Add your own sing-box JSON and select a profile. Grant VPN permission when connecting. Starting the tunnel does not guarantee server availability. Use network diagnostics to check connectivity. Do not share keys in chat.'))),
        ]),
        if (showAdvanced)
          _info(context, tt('Схемы URL-адресов', 'URL schemes'), tt('HTTPS-импорт JSON, VLESS и Hysteria 2; поддерживаются списки и Base64', 'HTTPS import of JSON, VLESS and Hysteria 2; lists and Base64 supported')),
      ]),
    ]);
}
