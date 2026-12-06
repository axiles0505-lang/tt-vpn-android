import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:file_selector/file_selector.dart';
import 'package:sing_box_flutter/sing_box_flutter.dart';
import 'profile.dart';
import 'account_panel.dart';

void main() => runApp(const TTApp());

class TTApp extends StatelessWidget {
  const TTApp({super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'TT VPN',
    theme: ThemeData.dark(useMaterial3: true).copyWith(
      colorScheme: ColorScheme.fromSeed(
        seedColor: const Color(0xffe53935), brightness: Brightness.dark),
      scaffoldBackgroundColor: const Color(0xff101114),
    ),
    home: const Home(),
  );
}

class Home extends StatefulWidget {
  const Home({super.key});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> {
  final _vpn = SingBoxFlutter();
  StreamSubscription<VpnStatus>? _events;
  VpnStatus _status = const VpnStatus(state: VpnConnectionState.disconnected);
  String? _profile;
  String? _core;
  String _message = '';
  bool _ready = false;
  bool _busy = false;
  bool get _active => _status.state == VpnConnectionState.connected ||
      _status.state == VpnConnectionState.connecting;
  bool get _idle => _status.state == VpnConnectionState.disconnected ||
      _status.state == VpnConnectionState.error;

  @override
  void initState() {
    super.initState();
    _run(_initialize);
  }

  Future<void> _run(Future<void> Function() task) async {
    if (_busy || !mounted) return;
    setState(() { _busy = true; _message = ''; });
    try {
      await task();
    } catch (_) {
      if (mounted) setState(() {
        _message = 'Операция не выполнена. Проверьте разрешения, профиль и сборку.';
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _initialize() async {
    const group = String.fromEnvironment('APP_GROUP');
    const provider = String.fromEnvironment('TUNNEL_BUNDLE_ID');
    if ((defaultTargetPlatform == TargetPlatform.iOS ||
        defaultTargetPlatform == TargetPlatform.macOS) &&
        (group.isEmpty || provider.isEmpty)) {
      throw StateError('Apple signing and tunnel extension are not configured');
    }
    await _events?.cancel();
    await _vpn.initialize(
      applicationId: 'com.ttvpn.platform',
      appGroup: group.isEmpty ? null : group,
      providerBundleIdentifier: provider.isEmpty ? null : provider,
      notificationTitle: 'TT VPN',
    );
    _events = _vpn.status.listen((value) {
      if (mounted) setState(() => _status = value);
    }, onError: (Object _) {
      if (mounted) setState(() {
        _ready = false;
        _message = 'Состояние VPN неизвестно. Повторите проверку.';
      });
    });
    final core = await _vpn.getVersion();
    final status = await _vpn.getStatus();
    if (mounted) setState(() {
      _core = core; _status = status; _ready = true;
    });
  }

  Future<void> _import() async {
    final file = await openFile(acceptedTypeGroups: const [
      XTypeGroup(label: 'sing-box JSON', extensions: ['json'],
        uniformTypeIdentifiers: ['public.json']),
    ]);
    if (file == null) return;
    if (await file.length() > 1024 * 1024) {
      throw const FormatException('Profile is too large');
    }
    final value = validateLocalProfile(await file.readAsString());
    await _vpn.checkConfig(value);
    if (mounted) setState(() {
      _profile = value;
      _message = 'Профиль проверен движком. Доступность сервера ещё не проверена.';
    });
  }

  Future<void> _connect() async {
    if (_profile == null) return;
    await _initialize();
    if (!_idle) return;
    await _vpn.checkConfig(_profile!);
    if (!await _vpn.requestPermission()) {
      if (mounted) setState(() => _message = 'Разрешение VPN не предоставлено.');
      return;
    }
    await _vpn.start(config: _profile!, name: 'TT VPN');
    final status = await _vpn.getStatus();
    if (mounted) setState(() => _status = status);
  }

  Future<void> _disconnect() async {
    await _vpn.stop();
    final status = await _vpn.getStatus();
    if (mounted) setState(() => _status = status);
  }

  @override
  void dispose() {
    unawaited(_events?.cancel());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final color = !_ready || _active ? Colors.orangeAccent : const Color(0xffe53935);
    final title = !_ready ? 'Движок не готов' :
      _status.state == VpnConnectionState.connected ? 'Туннель запущен' :
      _status.state == VpnConnectionState.connecting ? 'Подключение' :
      _status.state == VpnConnectionState.error ? 'Ошибка туннеля' :
      _status.state == VpnConnectionState.disconnected ? 'VPN отключён' : 'Изменение состояния';
    return Scaffold(
      appBar: AppBar(title: const Text('TT VPN'), actions: const [
        Padding(padding: EdgeInsets.all(16), child: Text('0.6 DEV')),
      ]),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 520),
        child: ListView(padding: const EdgeInsets.all(24), children: [
          const Center(child: Text('ВАШЕ СОЕДИНЕНИЕ')),
          const SizedBox(height: 24),
          Center(child: Container(
            width: 156, height: 156,
            decoration: BoxDecoration(shape: BoxShape.circle,
              border: Border.all(color: color, width: 2)),
            child: Center(child: _busy ? const CircularProgressIndicator() :
              Icon(Icons.power_settings_new, color: color, size: 72)),
          )),
          const SizedBox(height: 20),
          Center(child: Text(title, style: Theme.of(context).textTheme.headlineSmall)),
          const SizedBox(height: 10),
          const Text('Запуск туннеля не подтверждает доступ к серверу или защиту всего трафика.',
            textAlign: TextAlign.center),
          const SizedBox(height: 22),
          FilledButton(onPressed: _busy || !_ready ? null :
            _active ? () => _run(_disconnect) :
            _idle && _profile != null ? () => _run(_connect) : null,
            child: Text(_active ? 'ОТКЛЮЧИТЬСЯ' : 'ПОДКЛЮЧИТЬСЯ')),
          if (!_ready) OutlinedButton(onPressed: _busy ? null : () => _run(_initialize),
            child: const Text('Проверить движок')),
          const SizedBox(height: 16),
          Card(child: Padding(padding: const EdgeInsets.all(16), child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text('Профиль: ${_profile == null ? "не выбран" : "импортирован"}'),
              OutlinedButton(onPressed: _ready && !_busy && _idle ? () => _run(_import) : null,
                child: const Text('Импортировать sing-box JSON')),
              if (_profile != null) TextButton(
                onPressed: !_busy && _idle ? () => setState(() => _profile = null) : null,
                child: const Text('Удалить профиль из памяти')),
              const Text('Тестовый профиль должен принадлежать вам. Не передавайте ключи в чат.'),
            ],
          ))),
          if (_core != null) Text('Движок: $_core'),
          if (_message.isNotEmpty) Padding(padding: const EdgeInsets.all(8), child: Text(_message)),
          const SizedBox(height: 12),
          const AccountPanel(),
          const Text('Выбор страны будет доступен после интеграции с серверной платформой.'),
        ]),
      ))),
    );
  }
}
