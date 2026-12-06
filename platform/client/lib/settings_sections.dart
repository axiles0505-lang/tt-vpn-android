import 'package:flutter/material.dart';

/// Settings presentation only. Tunnel options are not written unless supported
/// by the native engine. Never expose imported credentials in this view.
class SettingsSections extends StatelessWidget {
  final bool compact;
  final ValueChanged<bool> onCompact;
  final bool showAdvanced;
  final ValueChanged<bool> onAdvanced;
  final bool canReset;
  final VoidCallback onReset;
  final String? coreVersion;
  final VoidCallback onSubscription;

  const SettingsSections({super.key, required this.compact,
    required this.onCompact, required this.showAdvanced,
    required this.onAdvanced, required this.canReset, required this.onReset,
    required this.coreVersion, required this.onSubscription});

  Widget _group(String title, List<Widget> children) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Padding(padding: const EdgeInsets.fromLTRB(4, 18, 4, 8),
        child: Text(title, style: const TextStyle(
          color: Color(0xffe57373), fontWeight: FontWeight.w700, fontSize: 13))),
      Card(child: Column(children: children)),
    ]);

  Widget _info(String title, String detail, {IconData? icon}) => ListTile(
    leading: icon == null ? null : Icon(icon),
    title: Text(title), subtitle: Text(detail,
      style: const TextStyle(color: Colors.white60, fontSize: 12)),
    dense: true,
  );

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      _group('ИНТЕРФЕЙС', [
        _info('Язык', 'Русский · другие языки пока недоступны', icon: Icons.language),
        _info('Тема оформления', 'Фирменная тёмная', icon: Icons.dark_mode_outlined),
        SwitchListTile(title: const Text('Компактный главный экран'),
          subtitle: const Text('Скрыть блок будущих функций'),
          value: compact, onChanged: onCompact),
        SwitchListTile(title: const Text('Расширенные настройки'),
          subtitle: const Text('Показывать технические параметры и ограничения'),
          value: showAdvanced, onChanged: onAdvanced),
      ]),
      _group('НАСТРОЙКИ ТУННЕЛЯ', [
        _info('Маршрутизация', 'По импортированной конфигурации sing-box', icon: Icons.alt_route),
        _info('Прокси для выбранных приложений', 'Отдельный редактор не подключён', icon: Icons.apps),
        _info('Защита при обрыве', 'Встроенное управление ещё не реализовано', icon: Icons.shield_outlined),
        if (showAdvanced) ...[
          _info('Фрагментация / шумы', 'Параметры Xray не переносятся автоматически в sing-box'),
          _info('Mux · TCP · XUDP', 'Редактор параметров пока не реализован'),
          _info('QUIC / тип IP / Inbounds', 'Определяются профилем; ручной редактор не подключён'),
          _info('TUN', 'Используется текущим движком; состояние зависит от VPN-службы'),
        ],
      ]),
      _group('ДОПОЛНИТЕЛЬНО', [
        ListTile(leading: const Icon(Icons.account_circle_outlined),
          title: const Text('Подписки'), trailing: const Icon(Icons.chevron_right),
          onTap: onSubscription),
        if (showAdvanced) ...[
          _info('LAN', 'Управление локальными подключениями не подключено'),
          _info('Автозапуск', 'Не реализован'),
          _info('Статистика и логи', 'Счётчики трафика и журнал пока не подключены'),
        ],
        ListTile(leading: const Icon(Icons.delete_outline, color: Color(0xffe57373)),
          title: const Text('Сброс локальных профилей'),
          subtitle: const Text('Удаление конфигураций из памяти приложения'),
          enabled: canReset, onTap: canReset ? onReset : null),
      ]),
      _group('ИНФОРМАЦИЯ', [
        _info('TT VPN', '0.10.0 DEV · sing-box ${coreVersion ?? "не инициализирован"}',
          icon: Icons.info_outline),
        const ExpansionTile(title: Text('FAQ'), children: [
          Padding(padding: EdgeInsets.all(16), child: Text(
            'Добавьте принадлежащий вам sing-box JSON и выберите профиль. '
            'Разрешите VPN при подключении. Запуск туннеля не гарантирует '
            'доступность сервера. Для проверки используйте диагностику сети. '
            'Ключи не отправляйте в чат.')),
        ]),
        if (showAdvanced)
          _info('Схемы URL-адресов', 'HTTPS-импорт полного sing-box JSON; другие форматы пока не поддерживаются'),
      ]),
    ]);
}
