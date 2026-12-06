import 'package:flutter/material.dart';
import 'language.dart';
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
  Locale? _lastLocale;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final locale = Localizations.localeOf(context);
    if (_lastLocale != null && locale != _lastLocale) _message = '';
    _lastLocale = locale;
  }

  Future<void> _refresh() async {
    if (_busy || _origin.isEmpty) return;
    final token = _token.text;
    _token.clear();
    setState(() { _busy = true; _snapshot = null; _message = ''; });
    try {
      final result = await SubscriptionApi(Uri.parse(_origin)).fetch(token);
      if (mounted) setState(() => _snapshot = result);
    } on SubscriptionUnauthorized {
      if (mounted) setState(() => _message = tt('Сессия истекла. Войдите в аккаунт заново.', 'Session expired. Sign in again.'));
    } catch (_) {
      if (mounted) setState(() => _message = tt('Не удалось проверить подписку. Проверьте доступность сайта и сетевые настройки.', 'Could not check the subscription. Check site availability and network settings.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() { _token.dispose(); super.dispose(); }

  @override
  Widget build(BuildContext context) {
    Localizations.localeOf(context); // Rebuild when language changes.
    final snapshot = _snapshot;
    final expiresAt = snapshot?.expiresAt;
    final state = switch (snapshot?.state) {
      SubscriptionState.none => tt('Нет подписки', 'No subscription'),
      SubscriptionState.expired => tt('Подписка закончилась', 'Subscription expired'),
      SubscriptionState.pendingActivation => tt('Ожидается активация', 'Activation pending'),
      SubscriptionState.active => tt('Подписка активна', 'Subscription active'),
      null => tt('Статус не проверен', 'Status unchecked'),
    };
    return Card(child: Padding(padding: const EdgeInsets.all(16), child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(tt('МОЯ ПОДПИСКА', 'MY SUBSCRIPTION'), style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 8),
        Text(state),
        if (expiresAt != null)
          Text(tt('Действует до: ${expiresAt.toLocal().toString().substring(0, 16)}', 'Valid until: ${expiresAt.toLocal().toString().substring(0, 16)}')),
        if (snapshot != null) Text(tt('Данные на момент проверки; не подтверждают связь с VPN-сервером.', 'Data as of the last check; it does not confirm VPN server connectivity.')),
        if (snapshot?.canRenew == true) Text(tt('Продление возможно через независимый кабинет после его запуска.', 'Renewal will be available through the independent account portal once launched.')),
        Text(tt('Проверка аккаунта не требует активного VPN или Telegram. Системная блокировка прямого трафика может ограничить доступ.', 'Account checks do not require an active VPN or Telegram. System lockdown may restrict access.')),
        if (_origin.isEmpty)
          Text(tt('Тестовый сервер аккаунтов не настроен.', 'The test account server is not configured.'))
        else ...[
          TextField(controller: _token, obscureText: true,
            autocorrect: false, enableSuggestions: false, enabled: !_busy,
            decoration: InputDecoration(labelText: tt('Тестовый токен сессии', 'Test session token'))),
          OutlinedButton(onPressed: _busy ? null : _refresh,
            child: Text(_busy ? tt('Проверяем…', 'Checking…') : tt('Проверить подписку', 'Check subscription'))),
        ],
        if (_message.isNotEmpty) Text(_message),
      ],
    )));
  }
}
