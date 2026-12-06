import 'dart:async';
import 'dart:convert';
import 'dart:ui' show FontFeature;
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:file_selector/file_selector.dart';
import 'package:sing_box_flutter/sing_box_flutter.dart';
import 'profile.dart';
import 'profile_library.dart';
import 'account_panel.dart';
import 'brand_art.dart';
import 'connectivity_probe.dart';
import 'settings_sections.dart';
import 'subscription_import.dart';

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

class _HomeState extends State<Home> with WidgetsBindingObserver {
  static const _widgetChannel = MethodChannel('com.ttvpn.platform/widget');
  bool _takingWidgetAction = false;
  final _vpn = SingBoxFlutter();
  StreamSubscription<VpnStatus>? _events;
  VpnStatus _status = const VpnStatus(state: VpnConnectionState.disconnected);
  final _profiles = ProfileLibrary();
  String? get _profile => _profiles.selected?.config;
  String? _core;
  String _message = '';
  bool _ready = false;
  bool _busy = false;
  int _tab = 0;
  bool _compact = false;
  bool _showAdvanced = false;
  ProbeResult? _probe;
  String _probeMessage = '';
  bool _probing = false;
  int _probeEpoch = 0;
  Timer? _timer;
  final Stopwatch _elapsed = Stopwatch();
  bool get _connected => _status.state == VpnConnectionState.connected;

  Future<void> _publishWidgetState({bool unknown = false}) async {
    if (defaultTargetPlatform != TargetPlatform.android) return;
    final state = unknown || !_ready ||
        (_idle && _profile == null) ? 'unknown' : _status.state.name;
    try {
      await _widgetChannel.invokeMethod<void>('setState', state);
    } catch (_) {
      // The widget bridge is optional on development hosts.
    }
  }

  void _applyStatus(VpnStatus value) {
    if (!mounted) return;
    if (value.state == VpnConnectionState.connected) {
      if (!_elapsed.isRunning) { _elapsed.reset(); _elapsed.start(); }
    } else { _elapsed.stop(); _elapsed.reset(); }
    setState(() {
      if (_status.state != value.state) {
        _probeEpoch++;
        _probe = null;
        _probeMessage = '';
      }
      _status = value;
    });
    unawaited(_publishWidgetState());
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
    if (defaultTargetPlatform == TargetPlatform.android) {
      WidgetsBinding.instance.addObserver(this);
      _widgetChannel.setMethodCallHandler((call) async {
        if (call.method == 'actionAvailable') await _consumeWidgetAction();
      });
    }
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted && _connected) setState(() {});
    });
    unawaited(_run(_initialize).then((_) => _consumeWidgetAction()));
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) unawaited(_consumeWidgetAction());
  }

  Future<void> _consumeWidgetAction() async {
    if (!mounted || !_ready || _takingWidgetAction ||
        defaultTargetPlatform != TargetPlatform.android ||
        WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) return;
    _takingWidgetAction = true;
    try {
      final requested = await _widgetChannel.invokeMethod<bool>('takeAction') ?? false;
      if (!requested || !mounted || _busy ||
          WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) return;
      setState(() => _tab = 0);
      await _run(() async {
        final status = await _vpn.getStatus();
        if (!mounted || WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) return;
        _applyStatus(status);
        if (_active) {
          await _disconnect();
        } else if (_idle && _profile != null) {
          await _connect();
        } else if (_idle) {
          setState(() => _message = 'Выберите профиль для подключения с виджета.');
        }
      });
    } catch (_) {
      // The widget is optional; its absence must not break normal operation.
    } finally {
      _takingWidgetAction = false;
    }
  }

  Future<void> _run(Future<void> Function() task) async {
    if (_busy || !mounted) return;
    setState(() { _busy = true; _message = ''; _probeEpoch++; _probe = null; _probeMessage = ''; });
    try {
      await task();
    } catch (_) {
      if (mounted) setState(() {
        _message = 'Операция не выполнена. Проверьте разрешения, профиль и сборку.';
      });
    } finally {
      if (mounted) {
        setState(() => _busy = false);
        unawaited(_publishWidgetState());
      }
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
        _probeEpoch++;
        _probe = null;
        _probeMessage = '';
        _elapsed.stop();
        _message = 'Состояние VPN неизвестно. Повторите проверку.';
      });
      unawaited(_publishWidgetState(unknown: true));
    });
    final core = await _vpn.getVersion();
    final status = await _vpn.getStatus();
    _applyStatus(status);
    if (mounted) {
      setState(() { _core = core; _ready = true; });
      unawaited(_publishWidgetState());
    }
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
      _profiles.add(file.name, value);
      _message = 'Профиль проверен движком. Доступность сервера ещё не проверена.';
    });
  }

  Future<void> _importSubscription() async {
    if (!mounted || !_ready || !_idle) return;
    String entered = '';
    final input = await showDialog<String>(context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Импорт по ссылке'),
        content: SingleChildScrollView(child: Column(
          mainAxisSize: MainAxisSize.min, children: [
          const Text('Вставьте HTTPS-ссылку на полный профиль sing-box JSON. '
            'Ссылка может содержать секретный токен. Не передавайте её другим.'),
          const SizedBox(height: 12),
          TextField(obscureText: true, autocorrect: false,
            enableSuggestions: false, maxLength: 4096,
            decoration: const InputDecoration(labelText: 'Ссылка подписки'),
            onChanged: (value) => entered = value),
        ])),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext),
            child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(dialogContext, entered),
            child: const Text('Далее')),
        ],
      ));
    entered = '';
    if (input == null || !mounted || !_idle) return;
    final uri = validateSubscriptionUrl(input);
    final confirmed = await showDialog<bool>(context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Загрузить профиль?'),
        content: Text('Источник: ${uri.host}\n\nЗагружайте конфигурации только '
          'от доверенного поставщика. Профиль может управлять маршрутизацией '
          'трафика. Автоматического подключения не будет.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('Импортировать')),
        ],
      ));
    if (confirmed != true || !mounted || !_idle) return;
    final value = await fetchSubscriptionProfile(uri);
    if (!mounted || !_idle) return;
    await _vpn.checkConfig(value);
    if (mounted && _idle) setState(() {
      _profiles.add(uri.host, value);
      _message = 'Профиль загружен и проверен движком. Подключение выполняется вручную.';
    });
  }

  Future<void> _chooseProfile() async {
    if (!_ready || _busy || !_idle) return;
    final items = _profiles.items;
    await showModalBottomSheet<void>(context: context,
      showDragHandle: true, isScrollControlled: true,
      builder: (sheetContext) => SafeArea(child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(sheetContext).height * .65),
        child: ListView(shrinkWrap: true, padding: const EdgeInsets.all(16), children: [
          const Text('VPN-профили', style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          const Text('Локальные профили хранятся только в памяти приложения.'),
          const SizedBox(height: 8),
          for (final item in items)
            ListTile(
              leading: Icon(identical(item, _profiles.selected) ? Icons.check_circle : Icons.public),
              title: Text(item.label, maxLines: 2, overflow: TextOverflow.ellipsis),
              onTap: () {
                Navigator.pop(sheetContext);
                if (mounted && !_busy && _idle) {
                  setState(() => _profiles.select(item));
                  unawaited(_publishWidgetState());
                }
              }),
          ListTile(leading: const Icon(Icons.add_circle_outline),
            title: const Text('Добавить профиль JSON'),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _idle) unawaited(_run(_import));
            }),
          ListTile(leading: const Icon(Icons.link),
            title: const Text('Импорт по HTTPS-ссылке'),
            subtitle: const Text('Полный профиль sing-box JSON'),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _idle) unawaited(_run(_importSubscription));
            }),
        ]),
      )),
    );
  }

  Future<void> _resetProfiles() async {
    if (_busy || !_idle) return;
    final confirm = await showDialog<bool>(context: context,
      builder: (context) => AlertDialog(title: const Text('Сбросить профили?'),
        content: const Text('Все локальные конфигурации будут удалены из памяти. Подписка не изменится.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Отмена')),
          TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('Удалить')),
        ]));
    if (confirm != true || !mounted || _busy || !_idle) return;
    setState(() {
      while (_profiles.selected != null) { _profiles.removeSelected(); }
      _probeEpoch++;
      _probe = null;
      _probeMessage = '';
    });
    unawaited(_publishWidgetState());
  }

  Future<void> _checkInternet() async {
    if (_busy || _probing || !_ready || !(_connected || _idle)) return;
    final epoch = _probeEpoch;
    setState(() { _probing = true; _probe = null; _probeMessage = ''; });
    try {
      final result = await probeConnectivity();
      if (mounted && epoch == _probeEpoch) setState(() => _probe = result);
    } catch (_) {
      if (mounted && epoch == _probeEpoch) setState(() {
        _probeMessage = 'Тестовый HTTPS-сервис недоступен. Причина пока неизвестна.';
      });
    } finally {
      if (mounted) setState(() => _probing = false);
    }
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
    if (defaultTargetPlatform == TargetPlatform.android) {
      unawaited(_publishWidgetState(unknown: true));
      WidgetsBinding.instance.removeObserver(this);
      _widgetChannel.setMethodCallHandler(null);
    }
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
      canConnect ? () => _run(_connect) :
      !_busy && _ready && _idle ? _chooseProfile : null;

    return Scaffold(
      appBar: AppBar(
        toolbarHeight: 68,
        backgroundColor: const Color(0xff101114),
        title: Row(children: [
          Container(width: 52, height: 52,
            alignment: Alignment.center,
            decoration: BoxDecoration(color: const Color(0xff101114),
              border: Border.all(color: const Color(0xff30323b)),
              borderRadius: BorderRadius.circular(12)),
            child: ClipRRect(borderRadius: BorderRadius.circular(11),
              child: Image.memory(brandArtwork, fit: BoxFit.cover, gaplessPlayback: true))),
          const SizedBox(width: 10),
          const Text('VPN', style: TextStyle(fontWeight: FontWeight.w800, letterSpacing: 2)),
        ]),
        actions: const [Padding(padding: EdgeInsets.only(right: 20), child: Center(child: Text('0.10 DEV', style: TextStyle(color: Colors.white54, fontSize: 12))))],
      ),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 560),
        child: IndexedStack(index: _tab, children: [
          _section([
            const Center(child: Text('ВАШЕ СОЕДИНЕНИЕ',
              style: TextStyle(color: Colors.white54, letterSpacing: 2, fontSize: 11))),
            const SizedBox(height: 22),
            Center(child: Semantics(button: true, enabled: action != null,
              label: _active ? 'Отключиться' : _profile == null ? 'Выбрать профиль' : 'Подключиться',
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
            Text(_connected ? 'Трафик не проверен'
              : _profile == null ? 'Нажмите, чтобы выбрать профиль'
              : 'Нажмите, чтобы подключиться',
              textAlign: TextAlign.center, style: const TextStyle(color: Colors.white60, fontSize: 12)),
            const SizedBox(height: 20),
            InkWell(borderRadius: BorderRadius.circular(20),
              onTap: _ready && !_busy && _idle ? _chooseProfile : null,
              child: _panel(Row(children: [
              Container(width: 46, height: 46, decoration: BoxDecoration(
                color: const Color(0xff272a32), borderRadius: BorderRadius.circular(13)),
                child: const Icon(Icons.public, color: Colors.white70)),
              const SizedBox(width: 12),
              Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('СЕРВЕР', style: TextStyle(fontSize: 10, color: Colors.white54, letterSpacing: 1)),
                Text(_profiles.selected?.label ?? 'Выберите профиль', maxLines: 2, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
                Text(_protocol, style: const TextStyle(fontSize: 12, color: Colors.white60)),
              ])),
              const Icon(Icons.chevron_right),
            ]))),
            const SizedBox(height: 12),
            if (!_compact) _panel(Column(children: [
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
            SettingsSections(
              compact: _compact,
              onCompact: (value) => setState(() => _compact = value),
              showAdvanced: _showAdvanced,
              onAdvanced: (value) => setState(() => _showAdvanced = value),
              canReset: !_busy && _idle && _profiles.selected != null,
              onReset: () => unawaited(_resetProfiles()),
              coreVersion: _core,
              onSubscription: () => setState(() => _tab = 1)),
            const SizedBox(height: 16),
            _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              const Text('ПРОФИЛЬ И ДВИЖОК', style: TextStyle(fontWeight: FontWeight.bold)),
              const SizedBox(height: 10),
              Text(_protocol),
              Text('Профилей в памяти: ${_profiles.items.length}'),
              OutlinedButton(onPressed: _ready && !_busy && _idle ? _chooseProfile : null,
                child: const Text('Выбрать профиль')),
              if (_core != null) Text('Движок: $_core'),
              OutlinedButton(onPressed: _ready && !_busy && _idle ? () => _run(_import) : null,
                child: const Text('Импортировать sing-box JSON')),
              if (_profile != null) TextButton(
                onPressed: !_busy && _idle ? () {
                  setState(_profiles.removeSelected);
                  unawaited(_publishWidgetState());
                } : null,
                child: const Text('Удалить выбранный профиль')),
              OutlinedButton(onPressed: _busy ? null : () => _run(_initialize),
                child: const Text('Проверить движок')),
              const Text('Не передавайте ключи в чат. Выбор страны и автоматический Smart Connect ещё не подключены.',
                style: TextStyle(color: Colors.white60, fontSize: 12)),
            ])),
            const SizedBox(height: 12),
            _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              const Text('ДИАГНОСТИКА СЕТИ', style: TextStyle(fontWeight: FontWeight.bold)),
              const SizedBox(height: 8),
              const Text('По нажатию отправляется один HTTPS-запрос в ipify.org. Сервис увидит внешний IP. Профиль, ключи и данные аккаунта не отправляются.',
                style: TextStyle(fontSize: 12, color: Colors.white70)),
              OutlinedButton(onPressed: !_busy && !_probing && _ready && (_idle || _connected)
                ? _checkInternet : null,
                child: Text(_probing ? 'Проверяем…' : 'Проверить интернет и IP')),
              if (_probe != null) ...[
                const Text('HTTPS-запрос выполнен', style: TextStyle(color: Colors.white)),
                SelectableText('Внешний IP: ${_probe!.address}'),
                Text('Время HTTPS-ответа: ${_probe!.responseTime.inMilliseconds} мс'),
              ],
              if (_probeMessage.isNotEmpty) Text(_probeMessage),
              const Text('Тест не измеряет скорость и не доказывает, что весь трафик проходит через VPN.',
                style: TextStyle(fontSize: 12, color: Colors.white60)),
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


