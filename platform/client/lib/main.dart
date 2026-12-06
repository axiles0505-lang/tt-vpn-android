import 'dart:async';
import 'dart:convert';
import 'dart:ui' show FontFeature;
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
    debugShowCheckedModeBanner: false,
    theme: ThemeData.dark(useMaterial3: true).copyWith(
      colorScheme: ColorScheme.fromSeed(
        seedColor: const Color(0xffe53935), brightness: Brightness.dark),
      scaffoldBackgroundColor: const Color(0xff101114),
      cardTheme: const CardThemeData(color: Color(0xff1b1d23), elevation: 0, margin: EdgeInsets.zero),
      navigationBarTheme: const NavigationBarThemeData(backgroundColor: Color(0xff17191e), indicatorColor: Color(0xff492224)),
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
  int _tab = 0;
  Timer? _timer;
  final Stopwatch _elapsed = Stopwatch();
  bool get _connected => _status.state == VpnConnectionState.connected;

  void _applyStatus(VpnStatus value) {
    if (!mounted) return;
    if (value.state == VpnConnectionState.connected) {
      if (!_elapsed.isRunning) { _elapsed.reset(); _elapsed.start(); }
    } else { _elapsed.stop(); _elapsed.reset(); }
    setState(() => _status = value);
  }

  String get _duration {
    final s = _elapsed.elapsed.inSeconds;
    String pad(int n) => n.toString().padLeft(2, '0');
    return '${pad(s ~/ 3600)}:${pad(s ~/ 60 % 60)}:${pad(s % 60)}';
  }

  String get _protocol {
    final profile = _profile;
    if (profile == null) return 'Профиль не выбран';
    final data = jsonDecode(profile) as Map<String, dynamic>;
    final types = <String>{};
    for (final key in ['outbounds', 'endpoints']) {
      final items = data[key];
      if (items is List) {
        for (final item in items) {
          if (item is Map && ['hysteria2','vless','shadowsocks','wireguard'].contains(item['type'])) {
            types.add(item['type'] as String);
          }
        }
      }
    }
    if (types.length != 1) return 'Мультипротокольный профиль';
    return switch (types.first) {
      'hysteria2' => 'Hysteria 2', 'vless' => 'VLESS',
      'wireguard' => 'WireGuard', _ => 'Shadowsocks',
    };
  }
  bool get _active => _status.state == VpnConnectionState.connected ||
      _status.state == VpnConnectionState.connecting;
  bool get _idle => _status.state == VpnConnectionState.disconnected ||
      _status.state == VpnConnectionState.error;

  @override
  void initState() {
    super.initState();
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted && _connected) setState(() {});
    });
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
      _applyStatus(value);
    }, onError: (Object _) {
      if (mounted) setState(() {
        _ready = false;
        _elapsed.stop();
        _message = 'Состояние VPN неизвестно. Повторите проверку.';
      });
    });
    final core = await _vpn.getVersion();
    final status = await _vpn.getStatus();
    _applyStatus(status);
    if (mounted) setState(() { _core = core; _ready = true; });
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
    _applyStatus(status);
  }

  Future<void> _disconnect() async {
    await _vpn.stop();
    final status = await _vpn.getStatus();
    _applyStatus(status);
  }

  @override
  void dispose() {
    _timer?.cancel();
    _elapsed.stop();
    unawaited(_events?.cancel());
    super.dispose();
  }

  Widget _section(List<Widget> children) => ListView(
    padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
    children: children,
  );

  Widget _panel(Widget child) => Container(
    padding: const EdgeInsets.all(16),
    decoration: BoxDecoration(color: const Color(0xff1b1d23),
      borderRadius: BorderRadius.circular(20),
      border: Border.all(color: const Color(0xff30323b))),
    child: child,
  );

  @override
  Widget build(BuildContext context) {
    const red = Color(0xffe53935);
    const green = Color(0xff35c780);
    // Green is reserved for verified traffic, not a native tunnel state.
    final color = !_ready || _active ? Colors.orangeAccent : red;
    final title = !_ready ? 'Статус неизвестен' :
      _connected ? 'Туннель запущен' :
      _status.state == VpnConnectionState.connecting ? 'Подключение' :
      _status.state == VpnConnectionState.error ? 'Ошибка подключения' :
      _idle ? 'VPN отключён' : 'Изменение состояния';
    final canConnect = !_busy && _ready && _idle && _profile != null;
    final canStop = !_busy && _active;
    final action = canStop ? () => _run(_disconnect) :
      canConnect ? () => _run(_connect) : null;

    return Scaffold(
      appBar: AppBar(
        backgroundColor: const Color(0xff101114),
        title: Row(children: [
          Container(width: 42, height: 42,
            alignment: Alignment.center,
            decoration: BoxDecoration(color: const Color(0xff101114),
              border: Border.all(color: const Color(0xff30323b)),
              borderRadius: BorderRadius.circular(12)),
            child: const SizedBox.expand(child: CustomPaint(painter: _TTMark()))),
          const SizedBox(width: 10),
          const Text('VPN', style: TextStyle(fontWeight: FontWeight.w800, letterSpacing: 2)),
        ]),
        actions: [const Text('0.7.1 DEV', style: TextStyle(color: Colors.white54, fontSize: 12)),
          IconButton(onPressed: () => setState(() => _tab = 2),
            tooltip: 'Настройки', icon: const Icon(Icons.settings_outlined))],
      ),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 560),
        child: IndexedStack(index: _tab, children: [
          _section([
            const Center(child: Text('ВАШЕ СОЕДИНЕНИЕ',
              style: TextStyle(color: Colors.white54, letterSpacing: 2, fontSize: 11))),
            const SizedBox(height: 22),
            Center(child: Semantics(button: true, enabled: action != null,
              label: _active ? 'Отключиться' : 'Подключиться',
              child: InkWell(onTap: action, customBorder: const CircleBorder(),
                child: Container(width: 184, height: 184,
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(shape: BoxShape.circle,
                    border: Border.all(color: color.withValues(alpha: .28), width: 2)),
                  child: Container(decoration: BoxDecoration(shape: BoxShape.circle,
                    color: color.withValues(alpha: .08),
                    border: Border.all(color: color, width: 2),
                    boxShadow: [BoxShadow(color: color.withValues(alpha: .10), blurRadius: 22)]),
                    child: Center(child: _busy
                      ? CircularProgressIndicator(color: color)
                      : Icon(Icons.power_settings_new_rounded, color: color, size: 78)),
                  ),
                ),
              ),
            )),
            const SizedBox(height: 20),
            Center(child: Text(title.toUpperCase(),
              style: TextStyle(color: color, fontWeight: FontWeight.w800, letterSpacing: 1.1))),
            const SizedBox(height: 6),
            Center(child: Text(_duration, style: const TextStyle(fontSize: 34,
              fontWeight: FontWeight.w300, letterSpacing: 2, fontFeatures: [FontFeature.tabularFigures()]))),
            Text(_connected ? 'Трафик ещё не проверен. Таймер показывает время работы туннеля в приложении.'
              : _profile == null ? 'Добавьте свой VPN-профиль для подключения.'
              : 'Подключение не подтверждено.',
              textAlign: TextAlign.center, style: const TextStyle(color: Colors.white60, fontSize: 12)),
            const SizedBox(height: 18),
            FilledButton(style: FilledButton.styleFrom(backgroundColor: red, foregroundColor: Colors.white,
              minimumSize: const Size.fromHeight(48)),
              onPressed: action, child: Text(_active ? 'ОТКЛЮЧИТЬСЯ' : 'ПОДКЛЮЧИТЬСЯ')),
            const SizedBox(height: 18),
            _panel(Row(children: [
              Container(width: 46, height: 46, decoration: BoxDecoration(
                color: const Color(0xff272a32), borderRadius: BorderRadius.circular(13)),
                child: const Icon(Icons.public, color: Colors.white70)),
              const SizedBox(width: 12),
              Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('СЕРВЕР', style: TextStyle(fontSize: 10, color: Colors.white54, letterSpacing: 1)),
                Text(_profile == null ? 'Выберите профиль' : 'Локальный профиль',
                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
                Text(_protocol, style: const TextStyle(fontSize: 12, color: Colors.white60)),
              ])),
              IconButton(tooltip: 'Импортировать профиль',
                onPressed: _ready && !_busy && _idle ? () => _run(_import) : null,
                icon: const Icon(Icons.chevron_right)),
            ])),
            const SizedBox(height: 12),
            _panel(Column(children: [
              _plannedSwitch(Icons.shield_outlined, 'Защита при обрыве', 'Не реализована в этой версии'),
              const Divider(height: 20, color: Color(0xff30323b)),
              _plannedSwitch(Icons.alt_route_rounded, 'Умная маршрутизация', 'Настройка появится после интеграции'),
            ])),
            const SizedBox(height: 12),
            _panel(ListTile(contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.account_circle_outlined, color: green),
              title: const Text('Моя подписка'), subtitle: const Text('Независимый личный кабинет'),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => setState(() => _tab = 1))),
            if (!_ready) OutlinedButton(onPressed: _busy ? null : () => _run(_initialize),
              child: const Text('Проверить движок')),
            if (_message.isNotEmpty) Padding(padding: const EdgeInsets.all(8), child: Text(_message)),
          ]),
          _section([const AccountPanel(),
            const SizedBox(height: 14),
            _panel(const Text('Оплата через СБП и восстановление по email появятся после подключения независимого сервера.'))]),
          _section([
            _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              const Text('ПРОФИЛЬ И ДВИЖОК', style: TextStyle(fontWeight: FontWeight.bold)),
              const SizedBox(height: 10),
              Text(_protocol),
              if (_core != null) Text('Движок: $_core'),
              OutlinedButton(onPressed: _ready && !_busy && _idle ? () => _run(_import) : null,
                child: const Text('Импортировать sing-box JSON')),
              if (_profile != null) TextButton(
                onPressed: !_busy && _idle ? () => setState(() => _profile = null) : null,
                child: const Text('Удалить профиль из памяти')),
              OutlinedButton(onPressed: _busy ? null : () => _run(_initialize),
                child: const Text('Проверить движок')),
              const Text('Не передавайте ключи в чат. Выбор страны и автоматический Smart Connect ещё не подключены.',
                style: TextStyle(color: Colors.white60, fontSize: 12)),
            ])),
            if (_message.isNotEmpty) Padding(padding: const EdgeInsets.all(8), child: Text(_message)),
          ]),
        ]),
      ))),
      bottomNavigationBar: NavigationBar(selectedIndex: _tab,
        onDestinationSelected: (index) => setState(() => _tab = index),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.power_settings_new), label: 'VPN'),
          NavigationDestination(icon: Icon(Icons.account_circle_outlined), label: 'Подписка'),
          NavigationDestination(icon: Icon(Icons.tune), label: 'Настройки'),
        ]),
    );
  }

  Widget _plannedSwitch(IconData icon, String title, String subtitle) => Row(
    children: [
      Icon(icon, color: Colors.white54), const SizedBox(width: 12),
      Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
        Text(subtitle, style: const TextStyle(color: Colors.white54, fontSize: 11)),
      ])),
      const Switch(value: false, onChanged: null),
    ],
  );
}


class _TTMark extends CustomPainter {
  const _TTMark();
  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.scale(size.width / 108, size.height / 108);
    final first = Path()..moveTo(35,35)..lineTo(59,35)..lineTo(55,44)
      ..lineTo(47,44)..lineTo(36,73)..lineTo(26,73)..lineTo(37,44)
      ..lineTo(31,44)..close();
    final second = Path()..moveTo(59,35)..lineTo(80,35)..lineTo(76,44)
      ..lineTo(69,44)..lineTo(58,73)..lineTo(48,73)..lineTo(59,44)
      ..lineTo(55,44)..close();
    canvas.drawPath(first, Paint()..color = Colors.white);
    canvas.drawPath(second, Paint()..color = const Color(0xffe53935));
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _TTMark oldDelegate) => false;
}
