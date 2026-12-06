import 'package:flutter/material.dart';
import 'subscription.dart';

/// Separate from native VPN lifecycle: account operations remain available
/// when the engine is unavailable. Development session entry only.
class AccountPanel extends StatefulWidget {
  const AccountPanel({super.key});
  @override
  State<AccountPanel> createState() => _AccountPanelState();
}

class _AccountPanelState extends State<AccountPanel> {
  static const _origin = String.fromEnvironment('TT_ACCOUNT_ORIGIN');
  final _token = TextEditingController();
  SubscriptionSnapshot? _snapshot;
  String _message = '';
  bool _busy = false;

  Future<void> _refresh() async {
    if (_busy || _origin.isEmpty) return;
    final token = _token.text;
    _token.clear();
    setState(() { _busy = true; _snapshot = null; _message = ''; });
    try {
      final result = await SubscriptionApi(Uri.parse(_origin)).fetch(token);
      if (mounted) setState(() => _snapshot = result);
    } on SubscriptionUnauthorized {
      if (mounted) setState(() => _message = 'Сессия истекла. Войдите в аккаунт заново.');
    } catch (_) {
      if (mounted) setState(() => _message = 'Не удалось проверить подписку. Проверьте доступность сайта и сетевые настройки.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() { _token.dispose(); super.dispose(); }

  @override
  Widget build(BuildContext context) {
    final snapshot = _snapshot;
    final state = switch (snapshot?.state) {
      SubscriptionState.none => 'Нет подписки',
      SubscriptionState.expired => 'Подписка закончилась',
      SubscriptionState.pendingActivation => 'Ожидается активация',
      SubscriptionState.active => 'Подписка активна',
      null => 'Статус не проверен',
    };
    return Card(child: Padding(padding: const EdgeInsets.all(16), child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('МОЯ ПОДПИСКА', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 8),
        Text(state),
        if (snapshot?.expiresAt != null)
          Text('Действует до: ${snapshot!.expiresAt!.toLocal().toString().substring(0, 16)}'),
        if (snapshot != null) const Text('Данные на момент проверки; не подтверждают связь с VPN-сервером.'),
        if (snapshot?.canRenew == true) const Text('Продление возможно через независимый кабинет после его запуска.'),
        const Text('Проверка аккаунта не требует активного VPN или Telegram. Системная блокировка прямого трафика может ограничить доступ.'),
        if (_origin.isEmpty)
          const Text('Тестовый сервер аккаунтов не настроен.')
        else ...[
          TextField(controller: _token, obscureText: true,
            autocorrect: false, enableSuggestions: false, enabled: !_busy,
            decoration: const InputDecoration(labelText: 'Тестовый токен сессии')),
          OutlinedButton(onPressed: _busy ? null : _refresh,
            child: Text(_busy ? 'Проверяем…' : 'Проверить подписку')),
        ],
        if (_message.isNotEmpty) Text(_message),
      ],
    )));
  }
}
