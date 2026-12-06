import 'package:flutter/material.dart';
import 'extra_network.dart';
import 'language.dart';

class ExtraNetworkPage extends StatefulWidget {
  final ExtraNetwork initial;
  const ExtraNetworkPage({super.key, required this.initial});
  @override
  State<ExtraNetworkPage> createState() => _ExtraNetworkPageState();
}
class _ExtraNetworkPageState extends State<ExtraNetworkPage> {
  late final rules = widget.initial.rules.toList();
  late bool socks = widget.initial.socks, http = widget.initial.http;
  late String socksPort = widget.initial.socksPort.toString(), httpPort = widget.initial.httpPort.toString();
  late String user = widget.initial.username, password = widget.initial.password;

  void error() => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(
    tt('Проверьте параметры, порты и пароль (не менее 8 символов).', 'Check settings, ports and password (at least 8 characters).'))));

  Future<void> add() async {
    var match = RouteMatch.domain;
    var action = RouteAction.block;
    var value = '';
    final result = await showDialog<CustomRule>(context: context, builder: (context) =>
      StatefulBuilder(builder: (context, update) => AlertDialog(
        title: Text(tt('Правило маршрутизации', 'Routing rule')),
        content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, children: [
          DropdownButton<RouteMatch>(value: match, isExpanded: true,
            items: [for (final x in RouteMatch.values) DropdownMenuItem(value: x, child: Text(x == RouteMatch.domain ? 'Domain suffix' : 'IP / CIDR'))],
            onChanged: (v) { if (v != null) update(() => match = v); }),
          DropdownButton<RouteAction>(value: action, isExpanded: true,
            items: [for (final x in RouteAction.values) DropdownMenuItem(value: x, child: Text(x.name.toUpperCase()))],
            onChanged: (v) { if (v != null) update(() => action = v); }),
          TextField(autocorrect: false, maxLength: 253,
            decoration: InputDecoration(hintText: match == RouteMatch.domain ? 'example.com' : '192.0.2.0/24'),
            onChanged: (v) => value = v),
          if (action == RouteAction.direct) Text(tt('Direct отправляет совпавший трафик вне удалённого VPN-сервера.', 'Direct sends matched traffic outside the remote VPN server.')),
        ])),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(tt('Отмена', 'Cancel'))),
          FilledButton(onPressed: () {
            try { Navigator.pop(context, CustomRule.fromJson(CustomRule(match, action, value).toJson())); }
            catch (_) { error(); }
          }, child: Text(tt('Добавить', 'Add'))),
        ],
      )));
    if (mounted && result != null) setState(() => rules.add(result));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(tt('Маршруты и локальные прокси', 'Routes and local proxies'))),
    body: ListView(padding: const EdgeInsets.all(16), children: [
      Text(tt('Правила исходного профиля имеют приоритет. DNS-порты исключены. Изменения применяются при следующем подключении.',
        'Original profile rules take precedence. DNS ports are excluded. Changes apply on the next connection.')),
      for (var n = 0; n < rules.length; n++) ListTile(
        title: Text(rules[n].value), subtitle: Text(rules[n].action.name.toUpperCase()),
        trailing: IconButton(icon: const Icon(Icons.delete_outline), onPressed: () => setState(() => rules.removeAt(n)))),
      OutlinedButton.icon(onPressed: rules.length >= 100 ? null : add,
        icon: const Icon(Icons.add), label: Text(tt('Добавить правило', 'Add rule'))),
      const Divider(),
      Text(tt('Локальные входящие прокси', 'Local proxy listeners'), style: Theme.of(context).textTheme.titleMedium),
      Text(tt('Только 127.0.0.1, с обязательной авторизацией. Не открываются для локальной сети.',
        '127.0.0.1 only, with required authentication. Not exposed to LAN.')),
      SwitchListTile(title: const Text('SOCKS5'), value: socks, onChanged: (v) => setState(() => socks = v)),
      if (socks) TextFormField(initialValue: socksPort, keyboardType: TextInputType.number,
        decoration: const InputDecoration(labelText: 'SOCKS5 port'), onChanged: (v) => socksPort = v),
      SwitchListTile(title: const Text('HTTP proxy'), value: http, onChanged: (v) => setState(() => http = v)),
      if (http) TextFormField(initialValue: httpPort, keyboardType: TextInputType.number,
        decoration: const InputDecoration(labelText: 'HTTP port'), onChanged: (v) => httpPort = v),
      if (socks || http) ...[
        TextFormField(initialValue: user, autocorrect: false, enableSuggestions: false,
          decoration: InputDecoration(labelText: tt('Пользователь', 'Username')), onChanged: (v) => user = v),
        TextFormField(initialValue: password, obscureText: true, autocorrect: false, enableSuggestions: false,
          decoration: InputDecoration(labelText: tt('Пароль', 'Password')), onChanged: (v) => password = v),
      ],
      const SizedBox(height: 16),
      FilledButton(onPressed: () {
        try {
          final x = ExtraNetwork(rules: rules, socks: socks, http: http,
            socksPort: int.tryParse(socksPort) ?? 0, httpPort: int.tryParse(httpPort) ?? 0,
            username: socks || http ? user : '', password: socks || http ? password : '');
          Navigator.pop(context, ExtraNetwork.fromJson(x.toJson()));
        } catch (_) { error(); }
      }, child: Text(tt('Проверить и сохранить', 'Validate and save'))),
    ]),
  );
}
