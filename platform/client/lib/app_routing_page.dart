import 'package:flutter/material.dart';
import 'app_routing.dart';
import 'appearance.dart';

class InstalledApp {
  final String packageId;
  final String label;
  const InstalledApp(this.packageId, this.label);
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

  bool get canSave => mode != AppRoutingMode.selected ||
      widget.apps.any((app) => selected.contains(app.packageId));

  @override
  Widget build(BuildContext context) {
    final visible = orderedApps(widget.apps, selected, mode, search);
    final content = SafeArea(child: Column(children: [
        Padding(padding: const EdgeInsets.all(16), child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          DropdownButtonFormField<AppRoutingMode>(
            initialValue: mode,
            decoration: const InputDecoration(labelText: 'Режим VPN'),
            items: const [
              DropdownMenuItem(value: AppRoutingMode.all, child: Text('Все приложения')),
              DropdownMenuItem(value: AppRoutingMode.selected, child: Text('Только выбранные')),
              DropdownMenuItem(value: AppRoutingMode.except, child: Text('Кроме выбранных')),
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
            child: Text('Отключите VPN для изменения маршрутизации.', style: TextStyle(color: Theme.of(context).brightness == Brightness.dark ? Colors.orangeAccent : const Color(0xff9a5500)))),
          Text(switch (mode) {
            AppRoutingMode.all => 'Все приложения направляются в туннель. Правила самого профиля сохраняются.',
            AppRoutingMode.selected => 'Выбранные приложения используют VPN. Остальные работают напрямую. TT VPN остаётся в туннеле для диагностики.',
            AppRoutingMode.except => 'Выбранные приложения работают напрямую. Остальные используют VPN.',
          }),
          const SizedBox(height: 8),
          Text('Настройка заменяет списки приложений импортированного профиля. При системной блокировке соединений без VPN исключённые приложения могут потерять доступ.',
            style: TextStyle(fontSize: 12, color: ttMuted(context))),
          if (mode != AppRoutingMode.all) ...[
            TextField(
              decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: 'Найти приложение'),
              onChanged: (value) => setState(() => search = value.trim().toLowerCase())),
            if (mode == AppRoutingMode.selected)
              TextButton(onPressed: !widget.editable ? null : () => setState(() {
                selected = widget.apps.map((app) => app.packageId).toSet().intersection(recommendedPackages);
              }), child: const Text('Выбрать рекомендованные')),
          ],
        ])),
        Expanded(child: mode == AppRoutingMode.all
          ? const Center(child: Text('Ограничения по приложениям отключены'))
          : ListView.builder(itemCount: visible.length, itemBuilder: (context, index) {
              final app = visible[index];
              return CheckboxListTile(
                key: ValueKey(app.packageId),
                value: selected.contains(app.packageId),
                title: Text(app.label),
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
            ? 'Сохранить' : 'Сохранить (${selected.length})')))),
      ]));
    if (widget.onSave != null) return content;
    return Scaffold(appBar: AppBar(title: const Text('Маршрутизация приложений')), body: content);
  }
}
