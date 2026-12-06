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
import 'subscription_batch.dart';
import 'clipboard_profile.dart';
import 'app_routing.dart';
import 'app_routing_page.dart';
import 'diagnostic_journal.dart';
import 'appearance.dart';
import 'smart_connect.dart';
import 'recovery_policy.dart';
import 'traffic_stats.dart';
import 'network_options.dart';
import 'network_options_page.dart';

void main() => runApp(const TTApp());

class TTApp extends StatefulWidget {
  const TTApp({super.key});
  @override
  State<TTApp> createState() => _TTAppState();
}

class _TTAppState extends State<TTApp> {
  final preference = ValueNotifier<ThemeMode>(ThemeMode.dark);

  @override
  void dispose() {
    preference.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => ValueListenableBuilder<ThemeMode>(
    valueListenable: preference,
    builder: (context, mode, _) => MaterialApp(
      title: 'TT VPN',
      debugShowCheckedModeBanner: false,
      theme: ttTheme(Brightness.light),
      darkTheme: ttTheme(Brightness.dark),
      themeMode: mode,
      home: Home(themePreference: preference),
    ),
  );
}

class Home extends StatefulWidget {
  final ValueNotifier<ThemeMode> themePreference;
  const Home({super.key, required this.themePreference});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> with WidgetsBindingObserver {
  static const _widgetChannel = MethodChannel('com.ttvpn.platform/widget');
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
  final _journal = DiagnosticJournal();
  final _smartHistory = SmartConnectHistory();
  final _recovery = RecoveryPolicy();
  NetworkOptions _networkOptions = const NetworkOptions();
  TrafficSample? _traffic;
  TrafficRate? _trafficRate;
  bool _trafficPending = false;
  int _trafficGeneration = 0;

  void _stopTraffic() {
    _trafficGeneration++;
    _traffic = null;
    _trafficRate = null;
    if (_android) {
      unawaited(_widgetChannel.invokeMethod<bool>('stopTraffic').then<void>((_) {}, onError: (Object _) {}));
    }
  }

  Future<void> _pollTraffic() async {
    if (!_android || !_foreground || !_connected || !_ready || _trafficPending || !mounted) return;
    _trafficPending = true;
    final generation = _trafficGeneration;
    TrafficSample? sample;
    try {
      final raw = await _widgetChannel.invokeMapMethod<Object?, Object?>('readTraffic');
      if (raw != null) sample = TrafficSample.fromMap(raw);
    } catch (_) {
      // Unavailable is distinct from a measured zero.
    } finally {
      _trafficPending = false;
    }
    if (!mounted || generation != _trafficGeneration || !_connected || !_foreground) return;
    setState(() {
      if (sample == null) {
        _traffic = null;
        _trafficRate = null;
      } else if (_traffic?.monotonicMs != sample.monotonicMs || _traffic?.session != sample.session) {
        _trafficRate = trafficRate(_traffic, sample);
        _traffic = sample;
      }
    });
  }

  Widget _trafficPanel() => _panel(Column(
    crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const Text('ТРАФИК VPN', style: TextStyle(fontWeight: FontWeight.bold)),
      const SizedBox(height: 10),
      if (_traffic == null) Text(_connected ? 'Ожидаем данные ядра…' : 'Подключитесь для просмотра статистики.')
      else Row(children: [
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('↓ Получено'),
          Text(formatTraffic(_traffic!.downloaded), style: const TextStyle(fontSize: 20)),
          Text(_trafficRate == null ? '—' : '${formatTraffic(_trafficRate!.downloadBytesPerSecond)}/с'),
        ])),
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('↑ Отправлено'),
          Text(formatTraffic(_traffic!.uploaded), style: const TextStyle(fontSize: 20)),
          Text(_trafficRate == null ? '—' : '${formatTraffic(_trafficRate!.uploadBytesPerSecond)}/с'),
        ])),
      ]),
      const SizedBox(height: 8),
      Text('Счётчики ядра за сеанс, не общий расход телефона и не остаток подписки.',
        style: TextStyle(fontSize: 12, color: ttMuted(context))),
    ]));
  bool? _systemAlwaysOn;
  bool? _systemLockdown;
  int _protectionRequest = 0;

  Future<void> _refreshProtection() async {
    if (!_android || !mounted) return;
    final request = ++_protectionRequest;
    Map<Object?, Object?>? value;
    try {
      value = await _widgetChannel.invokeMapMethod<Object?, Object?>('vpnProtectionStatus');
    } catch (_) {
      // Unknown is not equivalent to protection being enabled or disabled.
    }
    if (!mounted || request != _protectionRequest) return;
    final alwaysOn = value?['alwaysOn'];
    final lockdown = value?['lockdown'];
    setState(() {
      _systemAlwaysOn = alwaysOn is bool ? alwaysOn : null;
      _systemLockdown = lockdown is bool ? lockdown : null;
    });
  }

  Future<void> _openSystemVpnSettings() async {
    try {
      await _widgetChannel.invokeMethod<bool>('openVpnSettings');
    } catch (_) {
      if (mounted) setState(() => _message = 'Не удалось открыть настройки VPN Android.');
    }
  }
  bool _autoRecovery = false;
  bool _foreground = true;
  Timer? _retryTimer;
  LocalProfile? _recoveryProfile;

  void _cancelRecovery() {
    _retryTimer?.cancel();
    _retryTimer = null;
    _recovery.cancel();
    _recoveryProfile = null;
  }

  bool get _canRecover => mounted && _foreground && _android && _autoRecovery &&
    _ready && !_busy && !_storeFailed && _status.state == VpnConnectionState.error &&
    _recoveryProfile != null && identical(_recoveryProfile, _profiles.selected);

  void _maybeRecover() {
    if (!_canRecover || _retryTimer != null) return;
    final delay = _recovery.nextDelay(_status.message);
    if (delay == null) return;
    setState(() {
      _retryTimer = Timer(delay, () {
        if (!mounted) return;
        setState(() => _retryTimer = null);
        if (!_canRecover || _recovery.nextDelay(_status.message) == null ||
            !_recovery.consume()) return;
        unawaited(_run(_retryConnection, recovering: true));
      });
    });
  }

  Future<void> _retryConnection() async {
    final current = await _vpn.getStatus();
    _applyStatus(current);
    if (!mounted || !_foreground || !_autoRecovery || !_recovery.armed ||
        current.state != VpnConnectionState.error ||
        !_recovery.retryable(current.message) ||
        !identical(_recoveryProfile, _profiles.selected)) {
      _cancelRecovery();
      return;
    }
    final effective = await _effectiveProfile();
    if (effective == null || !mounted || !_foreground || !_recovery.armed ||
        !_autoRecovery || _status.state != VpnConnectionState.error) return;
    // Native start rechecks OS permission; recovery never opens a consent dialog.
    await _vpn.start(config: effective, name: 'TT VPN');
    _applyStatus(await _vpn.getStatus());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    if (!_foreground) { if (mounted) setState(_stopTraffic); }
    else { unawaited(_pollTraffic()); }
    if (!_foreground && _retryTimer != null) {
      _retryTimer?.cancel();
      if (mounted) setState(() => _retryTimer = null);
    }
    if (_foreground) { _maybeRecover(); unawaited(_refreshProtection()); }
  }
  bool _compact = false;
  bool _showAdvanced = false;
  ProbeResult? _probe;
  String _probeMessage = '';
  bool _probing = false;
  int _probeEpoch = 0;
  int? _autoProbeEpoch;
  bool _autoProbe = true;
  AppRoutingChoice? _routing;
  bool _routingInvalid = false;
  bool _storeLoaded = false;
  List<InstalledApp>? _routingApps;
  bool _loadingApps = false;
  bool _appsError = false;
  int _routingRevision = 0;

  Future<List<InstalledApp>> _installedApps() async {
    final raw = await _widgetChannel.invokeListMethod<Object?>('listApps');
    if (raw == null) throw StateError('App list unavailable');
    return raw.map((entry) {
      final app = entry as Map;
      return InstalledApp(app['package'] as String, app['label'] as String);
    }).toList();
  }

  Future<String?> _effectiveProfile() async {
    final raw = _profile;
    if (raw == null || !_android) return raw;
    if (_routingInvalid || _storeFailed) throw StateError('Routing storage unavailable');
    final configured = applyNetworkOptions(raw, _networkOptions);
    final routing = _routing;
    if (routing == null) return configured;
    final installed = routing.mode == AppRoutingMode.all
      ? <String>{}
      : (await _installedApps()).map((app) => app.packageId).toSet();
    return withAppRouting(configured, routing.mode, routing.packages, installed,
      ownPackage: 'com.ttvpn.platform');
  }

  Future<void> _editNetworkOptions() async {
    if (!_android || !_ready || _busy || !_idle || _storeFailed || _profile == null) return;
    final choice = await Navigator.of(context).push<NetworkOptions>(
      MaterialPageRoute(builder: (_) => NetworkOptionsPage(initial: _networkOptions)));
    if (choice == null || !mounted || !_idle || _busy) return;
    await _run(() async {
      final cleared = await _widgetChannel.invokeMethod<bool>('selectProfile', null);
      if (cleared != true || !mounted || !_idle) return;
      final previous = _networkOptions;
      _networkOptions = choice;
      try {
        final effective = await _effectiveProfile();
        if (effective == null) throw StateError('Missing profile');
        await _vpn.checkConfig(effective);
        _applyStatus(await _vpn.getStatus());
        if (!mounted || !_idle) {
          _networkOptions = previous;
          return;
        }
      } catch (_) {
        _networkOptions = previous;
        if (mounted) setState(() => _message = 'Движок не принял параметры. Сохранены прежние настройки.');
        return;
      }
      setState(() {
        _smartHistory.clear();
        _message = 'Сетевые параметры проверены. Применятся при следующем подключении.';
      });
      await _saveProfiles();
    });
  }

  Future<void> _loadRoutingApps() async {
    if (!_android || _loadingApps || !mounted) return;
    setState(() { _loadingApps = true; _appsError = false; });
    try {
      final apps = await _installedApps();
      if (mounted) setState(() => _routingApps = apps);
    } catch (_) {
      if (mounted) setState(() => _appsError = true);
    } finally {
      if (mounted) setState(() => _loadingApps = false);
    }
  }

  Future<void> _saveRoutingChoice(AppRoutingChoice choice) async {
    if (!_android || !_ready || _busy || !_idle) return;
    await _run(() async {
      await _widgetChannel.invokeMethod<bool>('selectProfile', null);
      if (!mounted || !_idle) return;
      setState(() {
        _routing = choice;
        _smartHistory.clear();
        _routingInvalid = false;
        _routingRevision++;
        _message = 'Маршрутизация сохранена. Подключитесь для применения.';
        _tab = 0;
      });
      await _saveProfiles();
    });
  }

  Widget _appsTab() {
    if (!_android) return const Center(child: Text('Выбор приложений пока доступен только на Android.'));
    if (_loadingApps && _routingApps == null) return const Center(child: CircularProgressIndicator());
    if (_appsError || _routingApps == null) {
      return Center(child: OutlinedButton(onPressed: _loadingApps ? null : _loadRoutingApps,
        child: const Text('Загрузить список приложений')));
    }
    return AppRoutingPage(key: ValueKey(_routingRevision), apps: _routingApps!,
      initial: _routing, editable: _ready && !_busy && _idle,
      onSave: (choice) => unawaited(_saveRoutingChoice(choice)));
  }

  bool _storeFailed = false;
  bool get _android => defaultTargetPlatform == TargetPlatform.android;
  bool get _verified => _ready && _connected && _probe != null;

  Future<void> _restoreProfiles() async {
    if (!_android || _storeLoaded) return;
    try {
      final raw = await _widgetChannel.invokeMethod<String>('loadProfiles');
      if (raw != null) {
        final data = jsonDecode(raw);
        if (data is! Map || data['autoProbe'] is! bool) {
          throw const FormatException('Invalid profile storage');
        }
        _profiles.restore(data['library']);
        _networkOptions = NetworkOptions.fromJson(data['networkOptions']);
        _autoRecovery = data['autoRecovery'] == true;
        _compact = data['compact'] == true;
        if (mounted) widget.themePreference.value = parseThemePreference(data['theme']);
        _showAdvanced = data['advanced'] == true;
        _autoProbe = data['autoProbePolicy'] == 2 ? data['autoProbe'] as bool : true;
        final routing = data['appRouting'];
        if (routing != null) {
          if (routing is! Map || routing['mode'] is! String ||
              routing['packages'] is! List ||
              (routing['packages'] as List).any((p) => p is! String)) {
            _routingInvalid = true;
            throw const FormatException('Invalid routing settings');
          }
          _routing = AppRoutingChoice(
            AppRoutingMode.values.byName(routing['mode'] as String),
            (routing['packages'] as List).cast<String>().toSet());
        }
      }
    } catch (_) {
      _storeFailed = true;
      _message = 'Не удалось прочитать защищённое хранилище. Сбросьте его в настройках при необходимости.';
    } finally {
      _storeLoaded = true;
    }
  }

  Future<void> _saveProfiles({bool reset = false}) async {
    if (!_android || !_storeLoaded || (_storeFailed && !reset)) return;
    try {
      await _widgetChannel.invokeMethod<bool>('saveProfiles', jsonEncode({
        'library': _profiles.snapshot(), 'autoProbe': _autoProbe, 'autoProbePolicy': 2,
        'compact': _compact, 'advanced': _showAdvanced, 'autoRecovery': _autoRecovery,
        'theme': widget.themePreference.value.name,
        'networkOptions': _networkOptions.toJson(),
        if (_routing != null) 'appRouting': {
          'mode': _routing!.mode.name, 'packages': _routing!.packages.toList(),
        },
      }));
      if (mounted && reset) setState(() => _storeFailed = false);
    } catch (_) {
      if (mounted) setState(() {
        _message = 'Не удалось сохранить профили в защищённом хранилище.';
      });
    }
  }

  void _maybeAutoProbe() {
    if (!mounted || !_autoProbe || !_ready || !_connected ||
        _busy || _probing || _autoProbeEpoch == _probeEpoch) return;
    _autoProbeEpoch = _probeEpoch;
    unawaited(_checkInternet(automatic: true));
  }

  Timer? _timer;
  final Stopwatch _elapsed = Stopwatch();
  bool get _connected => _status.state == VpnConnectionState.connected;

  Future<void> _syncWidgetProfile() async {
    if (defaultTargetPlatform != TargetPlatform.android) return;
    try {
      final effective = _ready ? await _effectiveProfile() : null;
      await _widgetChannel.invokeMethod<bool>('selectProfile', effective);
    } catch (_) {
      try { await _widgetChannel.invokeMethod<bool>('selectProfile', null); } catch (_) {}
      // An unavailable or invalid routing policy must never stage an unrestricted VPN.
    }
  }

  void _applyStatus(VpnStatus value) {
    if (!mounted) return;
    if (value.state == VpnConnectionState.disconnected ||
        (value.state == VpnConnectionState.error && !_recovery.retryable(value.message))) {
      _cancelRecovery();
    }
    if (value.state == VpnConnectionState.connected) {
      if (!_elapsed.isRunning) { _elapsed.reset(); _elapsed.start(); }
    } else { _elapsed.stop(); _elapsed.reset(); }
    setState(() {
      if (_status.state != value.state) {
        _stopTraffic();
        _journal.add(switch (value.state) {
          VpnConnectionState.disconnected => DiagnosticKind.disconnected,
          VpnConnectionState.connecting => DiagnosticKind.connecting,
          VpnConnectionState.connected => DiagnosticKind.connected,
          VpnConnectionState.disconnecting => DiagnosticKind.disconnecting,
          VpnConnectionState.error => DiagnosticKind.error,
        });
        _probeEpoch++;
        _probe = null;
        _probeMessage = '';
        _protectionRequest++;
        _systemAlwaysOn = null;
        _systemLockdown = null;
      }
      _status = value;
    });
    _maybeAutoProbe();
    _maybeRecover();
    if (_connected) unawaited(_refreshProtection());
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
    WidgetsBinding.instance.addObserver(this);
    _foreground = WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted && _connected) {
        setState(() {});
        unawaited(_pollTraffic());
      }
    });
    unawaited(_run(_initialize));
  }

  Future<void> _run(Future<void> Function() task, {bool recovering = false}) async {
    if (_busy || !mounted) return;
    if (!recovering) _cancelRecovery();
    setState(() { _busy = true; _message = ''; });
    try {
      await task();
    } catch (_) {
      if (mounted) setState(() {
        _message = 'Операция не выполнена. Проверьте разрешения, профиль и сборку.';
      });
    } finally {
      if (mounted) {
        setState(() => _busy = false);
        unawaited(_syncWidgetProfile());
        _maybeAutoProbe();
        _maybeRecover();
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
        _protectionRequest++;
        _systemAlwaysOn = null;
        _systemLockdown = null;
        _journal.add(DiagnosticKind.engineUnavailable);
        _probeEpoch++;
        _probe = null;
        _probeMessage = '';
        _elapsed.stop();
        _message = 'Состояние VPN неизвестно. Повторите проверку.';
      });
      unawaited(_syncWidgetProfile());
    });
    await _restoreProfiles();
    final core = await _vpn.getVersion();
    final status = await _vpn.getStatus();
    _applyStatus(status);
    if (mounted) {
      setState(() { _core = core; _ready = true; });
      unawaited(_syncWidgetProfile());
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
    await _saveProfiles();
  }

  Future<void> _pasteJson() async {
    if (!mounted || !_ready || !_idle) return;
    final clipboard = await Clipboard.getData(Clipboard.kTextPlain);
    if (!mounted || !_idle) return;
    final input = clipboard?.text;
    if (input == null || input.trim().isEmpty) {
      setState(() => _message = 'Буфер обмена пуст.');
      return;
    }
    ClipboardProfile parsed;
    try {
      parsed = parseClipboardProfile(input);
    } on FormatException catch (error) {
      // Only fixed messages may be displayed; JSON parser errors can contain credentials.
      const messages = <String, String>{
        'Invalid JSON': 'В буфере не JSON. Скопируйте JSON выбранного сервера в Happ.',
        'Expected an object': 'Нужен один JSON-профиль сервера, а не список.',
        'Missing outbounds': 'В JSON отсутствует список исходящих подключений.',
        'Expected one remote server': 'Нужен профиль с одним VPN-сервером.',
        'Unsupported Xray protocol': 'Поддерживаются Hysteria 2 и VLESS TCP / REALITY.',
        'Unsupported VLESS settings': 'Дополнительные параметры VLESS не поддерживаются.',
        'Unsupported REALITY settings': 'Неподдерживаемые параметры REALITY.',
        'Unsupported Hysteria or TLS configuration': 'Неподдерживаемые параметры Hysteria 2 или TLS.',
        'Additional TLS settings not supported': 'Дополнительные параметры TLS не поддерживаются.',
        'Unsupported QUIC options': 'Дополнительные параметры QUIC не поддерживаются.',
        'Additional transport settings not supported': 'Дополнительные параметры транспорта не поддерживаются.',
        'Additional proxy settings not supported': 'Дополнительные параметры прокси не поддерживаются.',
        'Missing required connection field': 'Отсутствует обязательный параметр подключения.',
        'Invalid server port': 'Неверный порт сервера.',
        'Unsupported ALPN': 'Неподдерживаемый ALPN.',
        'Profile is too large': 'Размер JSON превышает 1 МБ.',
      };
      if (mounted) setState(() => _message = messages[error.message] ??
        'Неподдерживаемая структура JSON. Выберите один профиль Hysteria 2 или VLESS TCP / REALITY.');
      return;
    } catch (_) {
      if (mounted) setState(() => _message = 'Не удалось прочитать профиль.');
      return;
    }
    final confirmed = await showDialog<bool>(context: context,
      builder: (context) => AlertDialog(
        title: const Text('Импорт JSON'),
        content: Text(parsed.converted
          ? 'Обнаружен совместимый профиль Xray. Создать тестовый профиль? '
            'Будет новая маршрутизация через один сервер, без исходных исключений и списка DNS-серверов. Поддерживаемые параметры подключения сохраняются; реализация TLS и транспорта отличается от Xray. '
            'Для разрешения имени сервера используется системный DNS; остальной DNS — через туннель. '
            'Импортируйте только разрешённый поставщиком профиль.'
          : 'Обнаружена конфигурация sing-box. Импортируйте только доверенный профиль. '
            'Подключение выполняется вручную.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Добавить')),
        ]));
    if (confirmed != true || !mounted || !_idle) return;
    await _vpn.checkConfig(parsed.config);
    if (mounted && _idle) setState(() {
      _profiles.add(parsed.label, parsed.config);
      _message = 'Профиль добавлен. Проверьте подключение вручную.';
    });
    await _saveProfiles();
  }

  Future<void> _acceptBatch(SubscriptionBatch batch) async {
    if (!mounted || !_idle) return;
    if (batch.profiles.isEmpty) {
      setState(() => _message = 'Совместимые серверы не найдены.');
      return;
    }
    final accepted = <LocalProfile>[];
    var skipped = batch.skipped;
    for (final profile in batch.profiles) {
      if (!mounted || !_idle) return;
      try {
        await _vpn.checkConfig(profile.config);
        accepted.add(LocalProfile(profile.label, profile.config));
      } catch (_) {
        skipped++;
      }
    }
    if (!mounted || !_idle) return;
    if (accepted.isEmpty) {
      setState(() => _message = 'Движок не принял ни один профиль.');
      return;
    }
    final staged = ProfileLibrary()..restore(_profiles.snapshot());
    final int added;
    try {
      added = staged.addBatch(accepted);
    } on StateError {
      setState(() => _message = 'В библиотеке максимум 20 уникальных профилей. Освободите место.');
      return;
    }
    if (added == 0) {
      setState(() => _message = 'Все совместимые профили уже добавлены. Пропущено: $skipped.');
      return;
    }
    final confirmed = await showDialog<bool>(context: context,
      builder: (context) => AlertDialog(
        title: const Text('Импорт серверов'),
        content: SingleChildScrollView(child: Column(
          mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('Новых: $added. Пропущено несовместимых: $skipped.'),
          const Text('Профили Xray преобразуются с упрощённой маршрутизацией. Исходные исключения и DNS могут отличаться. Подключение только вручную.'),
          const SizedBox(height: 8),
          for (final profile in staged.items.where((item) =>
              !_profiles.items.any((old) => old.config == item.config)))
            Text(profile.label, maxLines: 2, overflow: TextOverflow.ellipsis),
        ])),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Добавить')),
        ]));
    if (confirmed != true || !mounted || !_idle) return;
    setState(() {
      _profiles.restore(staged.snapshot());
      _message = 'Добавлено: $added. Пропущено: $skipped. Выберите сервер для подключения.';
    });
    await _saveProfiles();
  }

  Future<void> _pasteSubscription() async {
    if (!mounted || !_ready || !_idle) return;
    final clipboard = await Clipboard.getData(Clipboard.kTextPlain);
    if (!mounted || !_idle) return;
    final input = clipboard?.text;
    if (input == null || input.trim().isEmpty) {
      setState(() => _message = 'Буфер обмена пуст.');
      return;
    }
    final SubscriptionBatch batch;
    try { batch = parseSubscriptionBatch(input); }
    catch (_) {
      if (mounted) setState(() => _message = 'Формат списка серверов не поддерживается.');
      return;
    }
    await _acceptBatch(batch);
  }

  Future<void> _importSubscription() async {
    if (!mounted || !_ready || !_idle) return;
    String entered = '';
    final input = await showDialog<String>(context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Импорт по ссылке'),
        content: SingleChildScrollView(child: Column(
          mainAxisSize: MainAxisSize.min, children: [
          const Text('Вставьте HTTPS-ссылку на список серверов или JSON-профиль. '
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
    final batch = await fetchSubscriptionBatch(uri);
    if (!mounted || !_idle) return;
    await _acceptBatch(batch);
  }

  Future<void> _chooseProfile() async {
    if (!_ready || _busy || !_idle) return;
    final items = _profiles.items;
    final recommended = _smartHistory.recommend(items);
    await showModalBottomSheet<void>(context: context,
      showDragHandle: true, isScrollControlled: true,
      builder: (sheetContext) => SafeArea(child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(sheetContext).height * .65),
        child: ListView(shrinkWrap: true, padding: const EdgeInsets.all(16), children: [
          const Text('VPN-профили', style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          Text(_android ? 'Профили сохраняются в защищённом хранилище Android.' : 'Профили хранятся только в памяти приложения.'),
          const SizedBox(height: 8),
          if (recommended != null)
            ListTile(
              leading: const Icon(Icons.bolt),
              title: const Text('Smart Connect'),
              subtitle: Text('Рекомендуем: ${recommended.label} · HTTPS ${_smartHistory.median(recommended)?.inMilliseconds ?? 0} мс'),
              onTap: () {
                Navigator.pop(sheetContext);
                if (mounted && !_busy && _idle) {
                  setState(() => _profiles.select(recommended));
                  unawaited(_run(() async {
                    await _saveProfiles();
                    await _connect();
                  }));
                }
              }),
          if (recommended == null && items.isNotEmpty)
            const ListTile(leading: Icon(Icons.bolt_outlined),
              title: Text('Smart Connect'),
              subtitle: Text('Подключитесь к серверам для накопления результатов проверки.')),
          for (final item in items)
            ListTile(
              leading: Icon(identical(item, _profiles.selected) ? Icons.check_circle : Icons.public),
              title: Text(item.label, maxLines: 2, overflow: TextOverflow.ellipsis),
              subtitle: Text(_smartHistory.median(item) == null ? 'Нет свежей успешной проверки' : 'HTTPS: ${_smartHistory.median(item)!.inMilliseconds} мс'),
              onTap: () {
                Navigator.pop(sheetContext);
                if (mounted && !_busy && _idle) {
                  setState(() => _profiles.select(item));
                  unawaited(_saveProfiles());
                  unawaited(_syncWidgetProfile());
                }
              }),
          ListTile(leading: const Icon(Icons.add_circle_outline),
            title: const Text('Добавить профиль JSON'),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _idle) unawaited(_run(_import));
            }),
          ListTile(leading: const Icon(Icons.content_paste),
            title: const Text('Вставить JSON из буфера'),
            subtitle: const Text('sing-box / Xray Hysteria 2 / VLESS'),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _idle) unawaited(_run(_pasteJson));
            }),
          ListTile(leading: const Icon(Icons.playlist_add),
            title: const Text('Вставить список серверов'),
            subtitle: const Text('JSON, VLESS / Hysteria 2, Base64'),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _idle) unawaited(_run(_pasteSubscription));
            }),
          ListTile(leading: const Icon(Icons.link),
            title: const Text('Импорт по HTTPS-ссылке'),
            subtitle: const Text('Подписка или JSON-профиль'),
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
        content: const Text('Все локальные конфигурации будут удалены из приложения и его хранилища. Подписка не изменится.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Отмена')),
          TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('Удалить')),
        ]));
    if (confirm != true || !mounted || _busy || !_idle) return;
    setState(() {
      while (_profiles.selected != null) { _profiles.removeSelected(); }
      _routing = null;
      _networkOptions = const NetworkOptions();
      _routingInvalid = false;
      _routingRevision++;
      _probeEpoch++;
      _probe = null;
      _probeMessage = '';
    });
    await _saveProfiles(reset: true);
    unawaited(_syncWidgetProfile());
  }

  Future<void> _checkInternet({bool automatic = false}) async {
    if (_busy || _probing || !_ready || !(_connected || _idle)) return;
    final epoch = _probeEpoch;
    final measured = _connected ? _profiles.selected : null;
    setState(() { _probing = true; _probe = null; _probeMessage = ''; });
    try {
      final result = automatic
        ? await probeWithRetry(isCurrent: () => mounted && epoch == _probeEpoch && _connected && _autoProbe)
        : await probeConnectivity();
      if (result != null && mounted && epoch == _probeEpoch) setState(() {
        _probe = result;
        if (measured != null && _connected && identical(measured, _profiles.selected)) {
          _smartHistory.record(measured, result.responseTime);
        }
        _journal.add(DiagnosticKind.httpsPassed,
          responseMs: result.responseTime.inMilliseconds);
      });
    } catch (_) {
      if (mounted && epoch == _probeEpoch) setState(() {
        if (measured != null && _connected && identical(measured, _profiles.selected)) {
          _smartHistory.record(measured, null);
        }
        _journal.add(DiagnosticKind.httpsFailed);
        _probeMessage = 'Тестовый HTTPS-сервис недоступен. Причина пока неизвестна.';
      });
    } finally {
      if (mounted) {
        setState(() => _probing = false);
        _maybeAutoProbe();
      }
    }
  }

  Future<void> _connect() async {
    if (_profile == null) return;
    await _initialize();
    if (!_idle) return;
    final effective = await _effectiveProfile();
    if (effective == null) return;
    await _vpn.checkConfig(effective);
    if (!await _vpn.requestPermission()) {
      if (mounted) setState(() => _message = 'Разрешение VPN не предоставлено.');
      return;
    }
    if (_android && _autoRecovery) {
      _recovery.arm();
      _recoveryProfile = _profiles.selected;
    }
    await _vpn.start(config: effective, name: 'TT VPN');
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
    WidgetsBinding.instance.removeObserver(this);
    _stopTraffic();
    _cancelRecovery();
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
    decoration: BoxDecoration(color: ttPanel(context),
      borderRadius: BorderRadius.circular(20),
      border: Border.all(color: ttOutline(context))),
    child: child,
  );

  @override
  Widget build(BuildContext context) {
    final dark = Theme.of(context).brightness == Brightness.dark;
    final red = dark ? const Color(0xffe53935) : const Color(0xffb3261e);
    // Green is reserved for verified traffic, not a native tunnel state.
    final color = _verified ? (dark ? const Color(0xff35c780) : const Color(0xff08733f)) :
      !_ready || _active ? (dark ? Colors.orangeAccent : const Color(0xff9a5500)) : red;
    final title = !_ready ? 'Статус неизвестен' :
      _verified ? 'Интернет доступен' : _connected ? 'Туннель запущен' :
      _status.state == VpnConnectionState.connecting ? 'Подключение' :
      _status.state == VpnConnectionState.error ? 'Ошибка подключения' :
      _idle ? 'VPN отключён' : 'Изменение состояния';
    final canConnect = !_busy && _ready && _idle && _profile != null;
    final canStop = !_busy && _active;
    final action = canStop ? () => _run(_disconnect) :
      canConnect ? () => _run(_connect) : null;

    return Scaffold(
      appBar: AppBar(
        toolbarHeight: 68,
        backgroundColor: Theme.of(context).scaffoldBackgroundColor,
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
        actions: [Padding(padding: const EdgeInsets.only(right: 20), child: Center(child: Text('0.11.5 DEV', style: TextStyle(color: ttMuted(context), fontSize: 12))))],
      ),
      body: SafeArea(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 560),
        child: IndexedStack(index: _tab, children: [
          _section([
            SizedBox(height: _compact ? 8 : 26),
            Center(child: Semantics(button: true, enabled: action != null,
              label: _active ? 'Отключиться' : 'Подключиться',
              child: InkWell(onTap: action, customBorder: const CircleBorder(),
                child: Container(width: _compact ? 144 : 184, height: _compact ? 144 : 184,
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
            if (_retryTimer != null) Center(child: TextButton(
              onPressed: () => setState(_cancelRecovery),
              child: Text('Повторная попытка ${_recovery.attempts + 1}/3 · отменить'))),
            const SizedBox(height: 6),
            Center(child: Text(_duration, style: const TextStyle(fontSize: 34,
              fontWeight: FontWeight.w300, letterSpacing: 2, fontFeatures: [FontFeature.tabularFigures()]))),
            if (_connected) Text(_verified
              ? 'HTTPS: ${_probe!.responseTime.inMilliseconds} мс · IP: ${_probe!.address}'
              : _probing ? 'Проверяем интернет…'
              : _probeMessage.isNotEmpty ? 'Проверка интернета не пройдена' : 'Трафик не проверен',
              textAlign: TextAlign.center, style: TextStyle(color: ttMuted(context), fontSize: 12)),
            if (_connected && !_verified && !_probing)
              Center(child: TextButton(onPressed: _busy ? null : _checkInternet,
                child: const Text('Проверить интернет'))),
            const SizedBox(height: 20),
            if (_android && _connected) ...[_trafficPanel(), const SizedBox(height: 12)],
            InkWell(borderRadius: BorderRadius.circular(20),
              onTap: _ready && !_busy && _idle ? _chooseProfile : null,
              child: _panel(Row(children: [
              Container(width: 46, height: 46, decoration: BoxDecoration(
                color: dark ? const Color(0xff272a32) : const Color(0xffedf0f3), borderRadius: BorderRadius.circular(13)),
                child: Icon(Icons.public, color: ttMuted(context))),
              const SizedBox(width: 12),
              Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('СЕРВЕР', style: TextStyle(fontSize: 10, color: ttMuted(context), letterSpacing: 1)),
                Text(_profiles.selected?.label ?? 'Выберите профиль', maxLines: 2, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
                if (_profile != null) Text(_protocol, style: TextStyle(fontSize: 12, color: ttMuted(context))),
              ])),
              const Icon(Icons.chevron_right),
            ]))),
            if (!_ready) OutlinedButton(onPressed: _busy ? null : () => _run(_initialize),
              child: const Text('Проверить движок')),
            if (_message.isNotEmpty) Padding(padding: const EdgeInsets.all(8), child: Text(_message)),
          ]),
          _appsTab(),
          _section([const AccountPanel(),
            const SizedBox(height: 14),
            _panel(const Text('Оплата через СБП и восстановление по email появятся после подключения независимого сервера.'))]),
          _section([
            SettingsSections(
              networkOptions: _android ? ListTile(
                leading: const Icon(Icons.settings_ethernet),
                title: const Text('DNS · MTU · QUIC'),
                subtitle: Text(_networkOptions.isDefault ? 'Параметры исходного профиля' : 'Пользовательские настройки'),
                enabled: _ready && !_busy && _idle && !_storeFailed && _profile != null,
                onTap: _ready && !_busy && _idle && !_storeFailed && _profile != null ? _editNetworkOptions : null,
              ) : null,
              protection: _android ? Column(children: [
                ListTile(leading: const Icon(Icons.shield_outlined),
                  title: const Text('Kill Switch · системная защита'),
                  subtitle: Text(_systemLockdown == true && _systemAlwaysOn == true
                    ? 'Android сообщает: блокировка без VPN включена'
                    : _systemLockdown == false ? 'Блокировка без VPN не включена'
                    : 'Состояние блокировки не подтверждено'),
                  trailing: IconButton(onPressed: _refreshProtection,
                    tooltip: 'Проверить состояние', icon: const Icon(Icons.refresh))),
                const Padding(padding: EdgeInsets.symmetric(horizontal: 16),
                  child: Text('Поддержка постоянного VPN в TT VPN пока отключена. Системная блокировка может ограничить работу приложений вне туннеля.')),
                TextButton(onPressed: _openSystemVpnSettings,
                  child: const Text('Настройки VPN Android')),
              ]) : null,
              themeMode: widget.themePreference.value,
              onTheme: (mode) { widget.themePreference.value = mode; unawaited(_saveProfiles()); },
              compact: _compact,
              onCompact: (value) { setState(() => _compact = value); unawaited(_saveProfiles()); },
              showAdvanced: _showAdvanced,
              onAdvanced: (value) { setState(() => _showAdvanced = value); unawaited(_saveProfiles()); },
              canReset: !_busy && _idle && (_profiles.selected != null || _storeFailed),
              onReset: () => unawaited(_resetProfiles()),
              coreVersion: _core,
              appVersion: '0.11.5 DEV'),
            const SizedBox(height: 16),
            _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              const Text('ПРОФИЛЬ И ДВИЖОК', style: TextStyle(fontWeight: FontWeight.bold)),
              const SizedBox(height: 10),
              Text('Профилей: ${_profiles.items.length}'),
              const Text('Добавление и выбор профилей — в разделе VPN.'),
              if (_profile != null) TextButton(
                onPressed: !_busy && _idle ? () {
                  setState(_profiles.removeSelected);
                  unawaited(_saveProfiles());
                  unawaited(_syncWidgetProfile());
                } : null,
                child: const Text('Удалить выбранный профиль')),
              if (_ready) OutlinedButton(onPressed: _busy ? null : () => _run(_initialize),
                child: const Text('Проверить движок')),
              Text('Не передавайте ключи в чат. Smart Connect использует свежие результаты HTTPS-проверок, а не скорость загрузки.',
                style: TextStyle(color: ttMuted(context), fontSize: 12)),
            ])),
            const SizedBox(height: 12),
            _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              const Text('ДИАГНОСТИКА СЕТИ', style: TextStyle(fontWeight: FontWeight.bold)),
              if (_android) SwitchListTile(contentPadding: EdgeInsets.zero,
                title: const Text('Повтор подключения при ошибке'),
                subtitle: const Text('До 3 попыток при ошибке запуска, только в открытом приложении. Не блокирует трафик при обрыве.'),
                value: _autoRecovery,
                onChanged: _busy ? null : (value) {
                  setState(() { _autoRecovery = value; if (!value) _cancelRecovery(); });
                  unawaited(_saveProfiles());
                }),
              const SizedBox(height: 8),
              SwitchListTile(contentPadding: EdgeInsets.zero,
                title: const Text('Автопроверка при подключении'),
                subtitle: const Text('До трёх HTTPS-проверок ipify.org при запуске. Можно отключить.'),
                value: _autoProbe,
                onChanged: (value) {
                  setState(() { _autoProbe = value; if (value) _autoProbeEpoch = null; });
                  unawaited(_saveProfiles());
                  _maybeAutoProbe();
                }),
              Text('При проверке сервис ipify.org увидит внешний IP. Профиль, ключи и данные аккаунта не отправляются.',
                style: TextStyle(fontSize: 12, color: ttMuted(context))),
              OutlinedButton(onPressed: !_busy && !_probing && _ready && (_idle || _connected)
                ? _checkInternet : null,
                child: Text(_probing ? 'Проверяем…' : 'Проверить интернет и IP')),
              if (_probe != null) ...[
                const Text('HTTPS-запрос выполнен'),
                SelectableText('Внешний IP: ${_probe!.address}'),
                Text('Время HTTPS-ответа: ${_probe!.responseTime.inMilliseconds} мс'),
              ],
              if (_probeMessage.isNotEmpty) Text(_probeMessage),
              Text('Тест не измеряет скорость и не доказывает, что весь трафик проходит через VPN.',
                style: TextStyle(fontSize: 12, color: ttMuted(context))),
            ])),
            if (_android) ...[const SizedBox(height: 12), _trafficPanel()],
            const SizedBox(height: 12),
            _panel(ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: const Text('Журнал подключения'),
              subtitle: Text('Событий: ${_journal.entries.length} · только текущий сеанс приложения'),
              children: [
                const Text('История содержит только состояние VPN, время событий и результат HTTPS-проверки. IP, сайты и ключи не сохраняются.'),
                if (_journal.entries.isEmpty) const Padding(padding: EdgeInsets.all(12), child: Text('Событий пока нет.')),
                for (final entry in _journal.entries) ListTile(
                  dense: true,
                  title: Text(switch (entry.kind) {
                    DiagnosticKind.disconnected => 'VPN отключён',
                    DiagnosticKind.connecting => 'Подключение',
                    DiagnosticKind.connected => 'Туннель запущен',
                    DiagnosticKind.disconnecting => 'Отключение',
                    DiagnosticKind.error => 'Ошибка VPN',
                    DiagnosticKind.engineUnavailable => 'Движок недоступен',
                    DiagnosticKind.httpsPassed => 'HTTPS успешно: ${entry.responseMs} мс',
                    DiagnosticKind.httpsFailed => 'HTTPS-проверка не пройдена',
                  }),
                  subtitle: Text(TimeOfDay.fromDateTime(entry.at).format(context))),
                TextButton(onPressed: _journal.entries.isEmpty ? null : () => setState(_journal.clear),
                  child: const Text('Очистить журнал')),
              ])),
            if (_message.isNotEmpty) Padding(padding: const EdgeInsets.all(8), child: Text(_message)),
          ]),
        ]),
      ))),
      bottomNavigationBar: NavigationBar(selectedIndex: _tab,
        onDestinationSelected: (index) {
          setState(() => _tab = index);
          if (index == 1) unawaited(_loadRoutingApps());
        },
        destinations: const [
          NavigationDestination(icon: Icon(Icons.power_settings_new), label: 'VPN'),
          NavigationDestination(icon: Icon(Icons.apps), label: 'Приложения'),
          NavigationDestination(icon: Icon(Icons.account_circle_outlined), label: 'Подписка'),
          NavigationDestination(icon: Icon(Icons.tune), label: 'Настройки'),
        ]),
    );
  }

}
