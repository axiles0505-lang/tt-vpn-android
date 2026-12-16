import 'package:flutter/material.dart';
import 'language.dart';

class BackupPrompt extends StatefulWidget {
  final bool creating;
  const BackupPrompt({super.key, required this.creating});
  @override
  State<BackupPrompt> createState() => _BackupPromptState();
}

class _BackupPromptState extends State<BackupPrompt> {
  final key = GlobalKey<FormState>();
  final password = TextEditingController();
  final repeat = TextEditingController();
  @override
  void dispose() {
    password.clear();
    repeat.clear();
    password.dispose();
    repeat.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
          title: Text(widget.creating
              ? tt('Защитить копию', 'Protect backup')
              : tt('Открыть копию', 'Open backup')),
          content: SingleChildScrollView(
              child: Form(
                  key: key,
                  child: Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(widget.creating
                            ? tt(
                                'Копия содержит ключи серверов, избранное и ссылки подписок. Сохраните пароль отдельно. Восстановить его нельзя.',
                                'Includes server keys, favorites and subscription URLs. Store your password separately. It cannot be recovered.')
                            : tt(
                                'Открывайте только свои копии. Сначала покажем, сколько записей будет добавлено.',
                                'Open only your own backups. Review the number of additions before saving.')),
                        const SizedBox(height: 12),
                        TextFormField(
                            controller: password,
                            obscureText: true,
                            autocorrect: false,
                            enableSuggestions: false,
                            maxLength: 128,
                            enableIMEPersonalizedLearning: false,
                            keyboardType: TextInputType.visiblePassword,
                            decoration: InputDecoration(
                                labelText: tt('Пароль', 'Password')),
                            validator: (v) =>
                                (v ?? '').trim().runes.length < 12 ||
                                        (v ?? '').length > 256
                                    ? tt('Нужно не менее 12 символов',
                                        'At least 12 characters')
                                    : null),
                        if (widget.creating)
                          TextFormField(
                              controller: repeat,
                              obscureText: true,
                              autocorrect: false,
                              enableSuggestions: false,
                              maxLength: 128,
                              enableIMEPersonalizedLearning: false,
                              keyboardType: TextInputType.visiblePassword,
                              decoration: InputDecoration(
                                  labelText: tt(
                                      'Повторите пароль', 'Confirm password')),
                              validator: (v) => v == password.text
                                  ? null
                                  : tt('Пароли не совпадают',
                                      'Passwords differ')),
                      ]))),
          actions: [
            TextButton(
                onPressed: () => Navigator.pop(context),
                child: Text(tt('Отмена', 'Cancel'))),
            FilledButton(
                onPressed: () {
                  if (key.currentState!.validate())
                    Navigator.pop(context, password.text);
                },
                child: Text(tt('Продолжить', 'Continue'))),
          ]);
}
