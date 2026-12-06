import 'package:flutter/material.dart';
import 'appearance.dart';

/// Settings presentation only. Tunnel options are not written unless supported
/// by the native engine. Never expose imported credentials in this view.
class SettingsSections extends StatelessWidget {
  final ThemeMode themeMode;
  final ValueChanged<ThemeMode>? onTheme;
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

  const SettingsSections({super.key, required this.compact,
    required this.onCompact, required this.showAdvanced,
    required this.onAdvanced, required this.canReset, required this.onReset,
    required this.coreVersion, this.appVersion = '0.11.5 DEV', this.appRouting,
    this.themeMode = ThemeMode.dark, this.onTheme, this.protection, this.networkOptions});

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
      _group(context, 'ИНТЕРФЕЙС', [
        _info(context, 'Язык', 'Русский · другие языки пока недоступны', icon: Icons.language),
        ListTile(leading: const Icon(Icons.dark_mode_outlined),
          title: const Text('Тема оформления'),
          trailing: DropdownButton<ThemeMode>(
            value: themeMode,
            items: const [
              DropdownMenuItem(value: ThemeMode.dark, child: Text('Тёмная')),
              DropdownMenuItem(value: ThemeMode.light, child: Text('Светлая')),
              DropdownMenuItem(value: ThemeMode.system, child: Text('Системная')),
            ],
            onChanged: onTheme == null ? null : (value) {
              if (value != null) onTheme!(value);
            },
          )),
        SwitchListTile(title: const Text('Компактный главный экран'),
          subtitle: const Text('Уменьшить кнопку подключения и отступы'),
          value: compact, onChanged: onCompact),
        SwitchListTile(title: const Text('Расширенные настройки'),
          subtitle: const Text('Показывать технические параметры и ограничения'),
          value: showAdvanced, onChanged: onAdvanced),
      ]),
      _group(context, 'НАСТРОЙКИ ТУННЕЛЯ', [
        if (appRouting != null) appRouting!,
        if (protection != null) protection!
        else _info(context, 'Защита при обрыве', 'Системная защита для этой платформы ещё не подключена', icon: Icons.shield_outlined),
        if (showAdvanced) ...[
          if (networkOptions == null) _info(context, 'Фрагментация / шумы', 'Параметры Xray не переносятся автоматически в sing-box'),
          if (networkOptions == null) _info(context, 'Mux · TCP · XUDP', 'Определяются профилем'),
          if (networkOptions != null) networkOptions!
          else _info(context, 'QUIC / тип IP / Inbounds', 'Определяются профилем'),
          _info(context, 'TUN', 'Используется текущим движком; состояние зависит от VPN-службы'),
        ],
      ]),
      _group(context, 'ДОПОЛНИТЕЛЬНО', [
        if (showAdvanced) ...[
          if (networkOptions == null) _info(context, 'LAN', 'Определяется профилем'),
          _info(context, 'Автозапуск', 'Не реализован'),
          _info(context, 'Статистика', 'На Android счётчики ядра доступны на главном экране и в диагностике'),
        ],
        ListTile(leading: Icon(Icons.delete_outline, color: ttAccent(context)),
          title: const Text('Сброс локальных профилей'),
          subtitle: const Text('Удаление локальных конфигураций и настроек'),
          enabled: canReset, onTap: canReset ? onReset : null),
      ]),
      _group(context, 'ИНФОРМАЦИЯ', [
        _info(context, 'TT VPN', '$appVersion · sing-box ${coreVersion ?? "не инициализирован"}',
          icon: Icons.info_outline),
        const ExpansionTile(title: Text('FAQ'), children: [
          Padding(padding: EdgeInsets.all(16), child: Text(
            'Добавьте принадлежащий вам sing-box JSON и выберите профиль. '
            'Разрешите VPN при подключении. Запуск туннеля не гарантирует '
            'доступность сервера. Для проверки используйте диагностику сети. '
            'Ключи не отправляйте в чат.')),
        ]),
        if (showAdvanced)
          _info(context, 'Схемы URL-адресов', 'HTTPS-импорт полного sing-box JSON; другие форматы пока не поддерживаются'),
      ]),
    ]);
}
