import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'language.dart';
import 'app_routing.dart';
import 'appearance.dart';

class InstalledApp {
  final String packageId;
  final String label;
  final Uint8List? icon;
  final bool system;
  const InstalledApp(this.packageId, this.label, {this.icon, this.system = false});
}

/// Filter and sort a copy: marked apps first, then labels and package IDs.
List<InstalledApp> orderedApps(List<InstalledApp> apps, Set<String> selected,
    AppRoutingMode mode, String search) {
  final query = search.trim().toLowerCase();
  return apps.where((app) => app.label.toLowerCase().contains(query) ||
      app.packageId.toLowerCase().contains(query)).toList()
    ..sort((a, b) {
      if (mode == AppRoutingMode.selected) {
        final priority = (selected.contains(b.packageId) ? 1 : 0)
            .compareTo(selected.contains(a.packageId) ? 1 : 0);
        if (priority != 0) return priority;
      }
      final byName = a.label.toLowerCase().compareTo(b.label.toLowerCase());
      return byName != 0 ? byName : a.packageId.compareTo(b.packageId);
    });
}

class AppRoutingChoice {
  final AppRoutingMode mode;
  final Set<String> packages;
  AppRoutingChoice(this.mode, Set<String> packages)
      : packages = Set.unmodifiable(packages);
}

class AppRoutingPage extends StatefulWidget {
  final List<InstalledApp> apps;
  final AppRoutingChoice? initial;
  final ValueChanged<AppRoutingChoice>? onSave;
  final bool editable;
  const AppRoutingPage({super.key, required this.apps, this.initial,
    this.onSave, this.editable = true});

  @override
  State<AppRoutingPage> createState() => _AppRoutingPageState();
}

class _AppRoutingPageState extends State<AppRoutingPage> {
  late AppRoutingMode mode = widget.initial?.mode ?? AppRoutingMode.selected;
  late Set<String> selected = widget.initial?.packages.toSet() ??
      widget.apps.map((app) => app.packageId).toSet().intersection(recommendedPackages);
  String search = '';
  bool onlyMarked = false;
  bool showSystem = true;

  bool get canSave => mode != AppRoutingMode.selected ||
      widget.apps.any((app) => selected.contains(app.packageId));

  @override
  Widget build(BuildContext context) {
    final visible = orderedApps(widget.apps.where((app) =>
      (showSystem || !app.system) && (!onlyMarked || selected.contains(app.packageId))).toList(),
      selected, mode, search);
    final content = SafeArea(child: Column(children: [
        Padding(padding: const EdgeInsets.all(16), child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          DropdownButtonFormField<AppRoutingMode>(
            initialValue: mode,
            decoration: InputDecoration(labelText: tt('Режим VPN', 'VPN mode')),
            items: [
              DropdownMenuItem(value: AppRoutingMode.all, child: Text(tt('Все приложения', 'All apps'))),
              DropdownMenuItem(value: AppRoutingMode.selected, child: Text(tt('Только выбранные', 'Selected apps only'))),
              DropdownMenuItem(value: AppRoutingMode.except, child: Text(tt('Кроме выбранных', 'Except selected apps'))),
            ],
            onChanged: !widget.editable ? null : (value) {
              if (value == null || value == mode) return;
              setState(() {
                mode = value;
                selected = value == AppRoutingMode.selected
                  ? widget.apps.map((app) => app.packageId).toSet().intersection(recommendedPackages)
                  : <String>{};
              });
            }),
          const SizedBox(height: 8),
          if (!widget.editable) Padding(padding: const EdgeInsets.only(bottom: 8),
            child: Text(tt('Отключите VPN для изменения маршрутизации.', 'Disconnect VPN to change routing.'), style: TextStyle(color: Theme.of(context).brightness == Brightness.dark ? Colors.orangeAccent : const Color(0xff9a5500)))),
          Text(switch (mode) {
            AppRoutingMode.all => tt('Все приложения направляются в туннель. Правила самого профиля сохраняются.', 'All apps are routed into the tunnel. Profile rules are preserved.'),
            AppRoutingMode.selected => tt('Выбранные приложения используют VPN. Остальные работают напрямую. TT VPN остаётся в туннеле для диагностики.', 'Selected apps use VPN. Other apps connect directly. TT VPN stays in the tunnel for diagnostics.'),
            AppRoutingMode.except => tt('Выбранные приложения работают напрямую. Остальные используют VPN.', 'Selected apps connect directly. Other apps use VPN.'),
          }),
          const SizedBox(height: 8),
          Text(tt('Настройка заменяет списки приложений импортированного профиля. При системной блокировке соединений без VPN исключённые приложения могут потерять доступ.', 'This setting replaces the imported profile\'s app lists. Excluded apps may lose access when Android blocks connections without VPN.'),
            style: TextStyle(fontSize: 12, color: ttMuted(context))),
          if (mode != AppRoutingMode.all) ...[
            TextField(
              decoration: InputDecoration(prefixIcon: Icon(Icons.search), hintText: tt('Найти приложение', 'Find an app')),
              onChanged: (value) => setState(() => search = value.trim().toLowerCase())),
            Wrap(spacing: 4, runSpacing: 4, children: [
              FilterChip(label: Text(tt('Выбранные', 'Marked')), selected: onlyMarked,
                onSelected: (v) => setState(() => onlyMarked = v)),
              FilterChip(label: Text(tt('Системные', 'System')), selected: showSystem,
                onSelected: (v) => setState(() => showSystem = v)),
              PopupMenuButton<String>(
                tooltip: tt('Массовый выбор', 'Bulk selection'),
                enabled: widget.editable && visible.isNotEmpty,
                icon: const Icon(Icons.more_vert),
                onSelected: (action) => setState(() {
                  if (action == 'add') {
                    selected.addAll(visible.map((app) => app.packageId));
                  } else {
                    selected.removeAll(visible.map((app) => app.packageId));
                  }
                }),
                itemBuilder: (_) => [
                  PopupMenuItem(value: 'add', child: Text(tt('Отметить видимые', 'Mark visible'))),
                  PopupMenuItem(value: 'remove', child: Text(tt('Снять отметки с видимых', 'Unmark visible'))),
                ]),
            ]),
            Text(tt('Доступные приложения: ${visible.length} · выбранные: ${selected.length}',
              'Visible apps: ${visible.length} · marked: ${selected.length}')),
            if (mode == AppRoutingMode.selected)
              TextButton(onPressed: !widget.editable ? null : () => setState(() {
                selected = widget.apps.map((app) => app.packageId).toSet().intersection(recommendedPackages);
              }), child: Text(tt('Выбрать рекомендованные', 'Select recommended apps'))),
          ],
        ])),
        Expanded(child: mode == AppRoutingMode.all
          ? Center(child: Text(tt('Ограничения по приложениям отключены', 'Per-app restrictions disabled')))
          : ListView.builder(itemCount: visible.length, itemBuilder: (context, index) {
              final app = visible[index];
              return CheckboxListTile(
                key: ValueKey(app.packageId),
                value: selected.contains(app.packageId),
                secondary: app.icon == null ? const Icon(Icons.android) :
                  Image.memory(app.icon!, width: 36, height: 36, fit: BoxFit.contain,
                    errorBuilder: (context, error, stackTrace) => const Icon(Icons.android)),
                title: Text(app.system ? '* ${app.label}' : app.label),
                subtitle: Text(app.packageId, maxLines: 1, overflow: TextOverflow.ellipsis),
                onChanged: !widget.editable ? null : (value) => setState(() {
                  if (value == true) { selected.add(app.packageId); }
                  else { selected.remove(app.packageId); }
                }));
            })),
        Padding(padding: const EdgeInsets.all(16), child: SizedBox(width: double.infinity,
          child: FilledButton(onPressed: canSave && widget.editable ? () {
            final choice = AppRoutingChoice(mode,
              mode == AppRoutingMode.all ? <String>{} :
              selected.intersection(widget.apps.map((app) => app.packageId).toSet()));
            if (widget.onSave != null) {
              widget.onSave!(choice);
            } else {
              Navigator.pop(context, choice);
            }
          } : null, child: Text(mode == AppRoutingMode.all
            ? tt('Сохранить', 'Save') : tt('Сохранить (${selected.length})', 'Save (${selected.length})'))))),
      ]));
    if (widget.onSave != null) return content;
    return Scaffold(appBar: AppBar(title: Text(tt('Маршрутизация приложений', 'App routing'))), body: content);
  }
}
