import 'package:flutter/material.dart';

import 'language.dart';
import 'profile_library.dart';
import 'trial_pairing.dart';

class PairingDialog extends StatefulWidget {
  final Future<ProfileLibrary> Function(TrialPreview) stage;
  final int existing;
  const PairingDialog({super.key, required this.stage, required this.existing});

  @override
  State<PairingDialog> createState() => _PairingDialogState();
}

class _PairingDialogState extends State<PairingDialog>
    with WidgetsBindingObserver {
  final _field = TextEditingController();
  final _access = TrialPairing();
  TrialPreview? _preview;
  ProfileLibrary? _staged;
  bool _pending = false;
  String? _error;
  bool get _open => mounted && ModalRoute.of(context)?.isCurrent == true;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed && _open) _cancel();
  }

  void _cancel() {
    _access.close();
    _field.clear();
    Navigator.pop(context);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _access.close();
    _field.dispose();
    super.dispose();
  }

  Future<void> _next() async {
    if (_pending || !_open) return;
    final shown = _preview;
    final input = _field.text.trim();
    if (shown == null && !TrialPairing.validCode(input)) {
      setState(() => _error = tt('Введите код TT- и 32 символа.',
          'Enter TT- followed by 32 characters.'));
      return;
    }
    FocusScope.of(context).unfocus();
    _field.clear();
    setState(() {
      _pending = true;
      _error = null;
    });
    try {
      if (shown == null) {
        final preview = await _access.open(input);
        if (!_open) return;
        final staged = await widget.stage(preview);
        if (!_open) return;
        setState(() {
          _preview = preview;
          _staged = staged;
          _pending = false;
        });
      } else {
        await _access.confirm(shown);
        if (_open) Navigator.pop(context, _staged);
      }
    } catch (error) {
      if (!_open) return;
      _access.close();
      setState(() {
        _pending = false;
        _error = switch (error) {
          PairingFailure.denied => tt(
              'Код недействителен или доступ истёк. Запросите новый код.',
              'Invalid code or expired access. Request a new code.'),
          PairingFailure.changed => tt(
              'Список изменился. Получите новый код и проверьте список ещё раз.',
              'The list has changed. Request a new code and review again.'),
          PairingFailure.invalid => tt(
              'Стенд прислал неподдерживаемые профили.',
              'Unsupported demo profiles.'),
          StateError() => tt(
              'Проверьте состояние VPN и свободное место в списке серверов.',
              'Check VPN status and available profile space.'),
          _ => tt(
              'Стенд недоступен. Проверьте соединение и запросите новый код.',
              'Demo unavailable. Check the connection and request a new code.'),
        };
        _preview = null;
        _staged = null;
        _failed = true;
      });
    }
  }

  bool _failed = false;
  @override
  Widget build(BuildContext context) {
    final preview = _preview;
    final added = (_staged?.items.length ?? widget.existing) - widget.existing;
    return AlertDialog(
      scrollable: true,
      title: Text(preview == null
          ? tt('Код кабинета', 'Account code')
          : tt('Проверка серверов', 'Review servers')),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (_failed)
            Text(tt('Профили не изменены.', 'Profiles unchanged.'))
          else if (_pending)
            Text(tt('Проверяем доступ…', 'Checking access…'))
          else if (preview == null) ...[
            Text(tt(
                'Только для локального стенда TT VPN. Введите одноразовый код с сайта или из Mini App.',
                'Local TT VPN demo only. Enter the one-time code from the website or Mini App.')),
            const SizedBox(height: 12),
            TextField(
              controller: _field,
              obscureText: true,
              autocorrect: false,
              enableSuggestions: false,
              enableIMEPersonalizedLearning: false,
              autofillHints: null,
              keyboardType: TextInputType.visiblePassword,
              onSubmitted: (_) => _next(),
              decoration: InputDecoration(
                  labelText: tt('Одноразовый код', 'One-time code')),
            ),
          ] else ...[
            for (final profile in preview.profiles)
              Text(profile.label,
                  style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 10),
            Text(tt('Новых серверов $added. Прежний выбор сохранится.',
                '$added new servers. Your existing selection will stay.')),
            Text(tt('Это тестовые профили без подключения и автообновления.',
                'Demo profiles only. No connection or automatic refresh.')),
          ],
          if (_error != null)
            Semantics(
                liveRegion: true,
                child: Text(_error!,
                    style:
                        TextStyle(color: Theme.of(context).colorScheme.error))),
        ],
      ),
      actions: [
        TextButton(
            onPressed: _cancel,
            child: Text(_failed || (preview != null && added == 0)
                ? tt('Закрыть', 'Close')
                : tt('Отмена', 'Cancel'))),
        if (!_failed && !_pending && (preview == null || added > 0))
          FilledButton(
              onPressed: _next,
              child: Text(preview == null
                  ? tt('Показать серверы', 'Preview servers')
                  : tt('Импортировать', 'Import'))),
      ],
    );
  }
}
