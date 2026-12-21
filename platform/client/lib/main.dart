import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'language.dart';
import 'package:flutter/services.dart';
import 'package:file_selector/file_selector.dart';
import 'package:sing_box_flutter/sing_box_flutter.dart';
import 'profile_library.dart';
import 'account_panel.dart';
import 'brand_art.dart';
import 'connectivity_probe.dart';
import 'settings_sections.dart';
import 'subscription_import.dart';
import 'qr_import.dart';
import 'profile_export.dart';
import 'backup_prompt.dart';
import 'portable_backup.dart';
import 'pairing_dialog.dart';
import 'trial_pairing.dart';
import 'subscription_summary.dart';
import 'profile_safety.dart';
import 'subscription_health.dart';
import 'qr_scanner_page.dart';
import 'subscription_batch.dart';
import 'saved_subscription.dart';
import 'subscription_catalog.dart';
import 'clipboard_profile.dart';
import 'app_routing.dart';
import 'app_routing_page.dart';
import 'diagnostic_journal.dart';
import 'appearance.dart';
import 'smart_connect.dart';
import 'tcp_probe_page.dart';
import 'server_list.dart';
import 'recovery_policy.dart';
import 'traffic_stats.dart';
import 'network_options.dart';
import 'network_options_page.dart';
import 'extra_network.dart';
import 'extra_network_page.dart';
import 'package:qr_flutter/qr_flutter.dart';

const _appId = String.fromEnvironment('TT_APP_ID', defaultValue: 'com.ttvpn.platform');
const _version = '0.15.19 · TEST 55';

void main() => runApp(const TTApp());

class TTApp extends StatefulWidget {
  final DateTime Function() now;
  const TTApp({super.key, this.now = DateTime.now});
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
    builder: (context, mode, _) => ValueListenableBuilder<AppLanguage>(
      valueListenable: appLanguage,
      builder: (context, language, _) => MaterialApp(
      locale: Locale(language.name),
      supportedLocales: const [Locale('ru'), Locale('en')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      title: 'TT VPN',
      debugShowCheckedModeBanner: false,
      theme: ttTheme(Brightness.light),
      darkTheme: ttTheme(Brightness.dark),
      themeMode: mode,
      builder: (context, child) => ValueListenableBuilder<AppFontSize>(
        valueListenable: appFontSize,
        builder: (context, size, _) {
          final media = MediaQuery.of(context);
          return MediaQuery(data: media.copyWith(
            textScaler: TextScaler.linear(media.textScaler.scale(16) / 16 * fontMultiplier(size))),
            child: child ?? const SizedBox.shrink());
        }),
      home: Home(themePreference: preference, now: widget.now),
    )),
  );
}

class Home extends StatefulWidget {
  final ValueNotifier<ThemeMode> themePreference;
  final DateTime Function() now;
  const Home({super.key, required this.themePreference, this.now = DateTime.now});
  @override
  State<Home> createState() => _HomeState();
}

typedef _TunnelSettings = ({
  NetworkOptions network,
  ExtraNetwork extra,
  AppRoutingChoice? routing,
});

class _HomeState extends State<Home> with WidgetsBindingObserver {
  static const _widgetChannel = MethodChannel('com.ttvpn.platform/widget');
  final _vpn = SingBoxFlutter();
  StreamSubscription<VpnStatus>? _events;
  VpnStatus _status = const VpnStatus(state: VpnConnectionState.disconnected);
  int _nativeStatusRevision = 0;
  int _lastStopConflict = 0;
  int _foregroundEpoch = 0;
  bool _resumeStatusUnconfirmed = false;
  final _profiles = ProfileLibrary();
  String? get _profile => _profiles.selected?.config;
  bool get _offlineSample => TrialPreview.isSample(_profile);
  String? _core;
  String _message = '';
  bool _ready = false;
  bool _busy = false;
  int _tab = 0;
  final _journal = DiagnosticJournal();
  final _smartHistory = SmartConnectHistory();
  final _recovery = RecoveryPolicy();
  NetworkOptions _networkOptions = const NetworkOptions();
  ExtraNetwork _extraNetwork = const ExtraNetwork();
  var _subscriptions = SubscriptionCatalog();
  // Only for the lifetime of this exact attempt. No URLs or error text in
  // history, backups or diagnostics. A new snapshot falls back to timestamps.
  final _refreshIssues = Expando<SubscriptionIssue>();
  bool _deadlinesOnly = false;

  // A filter that disappeared after renewal must not silently return when
  // another subscription approaches its deadline later in the session.
  void _checkDeadlineFilter(DateTime now) {
    if (!_deadlinesOnly) return;
    final sources = _subscriptions.sources;
    if (sources.length < 2 || !sources.any((s) => expiryWarning(s, now) != null)) {
      _deadlinesOnly = false;
    }
  }

  void _replaceSubscriptions(SubscriptionCatalog next) {
    // Keep a newly added or readdressed subscription visible after saving.
    if (_deadlinesOnly && next.sources.any((s) => _subscriptions.get(s.uri) == null)) {
      _deadlinesOnly = false;
    }
    _subscriptions = next;
    _checkDeadlineFilter(widget.now().toUtc());
  }

  static const _trafficSupported = bool.fromEnvironment('TT_VPN_TRAFFIC_AVAILABLE', defaultValue: true);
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
    if (!_trafficSupported || !_android || !_foreground || !_connected || !_ready || _trafficPending || !mounted) return;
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

  Widget _trafficPanel() => !_trafficSupported
      ? _panel(Row(children: [
          const Icon(Icons.info_outline, size: 20),
          const SizedBox(width: 10),
          Expanded(child: Text(tt('Статистика VPN временно недоступна.', 'VPN traffic statistics temporarily unavailable.'))),
        ]))
      : _panel(Column(
    crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(tt('ТРАФИК VPN', 'VPN TRAFFIC'), style: TextStyle(fontWeight: FontWeight.bold)),
      const SizedBox(height: 10),
      if (_traffic == null) Text(_connected ? tt('Данные трафика пока недоступны.', 'Traffic data not available yet.') : tt('Подключитесь для просмотра статистики.', 'Connect to view statistics.'))
      else Row(children: [
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tt('↓ Получено', '↓ Downloaded')),
          Text(formatTraffic(_traffic!.downloaded), style: const TextStyle(fontSize: 20)),
          Text(_trafficRate == null ? '—' : tt('${formatTraffic(_trafficRate!.downloadBytesPerSecond)}/с', '${formatTraffic(_trafficRate!.downloadBytesPerSecond)}/s')),
        ])),
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tt('↑ Отправлено', '↑ Uploaded')),
          Text(formatTraffic(_traffic!.uploaded), style: const TextStyle(fontSize: 20)),
          Text(_trafficRate == null ? '—' : tt('${formatTraffic(_trafficRate!.uploadBytesPerSecond)}/с', '${formatTraffic(_trafficRate!.uploadBytesPerSecond)}/s')),
        ])),
      ]),
      const SizedBox(height: 8),
      Text(tt('Счётчики ядра за сеанс, не общий расход телефона и не остаток подписки.', 'Core counters for this session, not total phone usage or subscription balance.'),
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
      if (mounted) setState(() => _message = tt('Не удалось открыть настройки VPN Android.', 'Could not open Android VPN settings.'));
    }
  }
  bool _autoRecovery = false;
  bool _foreground = true;
  Completer<void>? _permissionResume;
  Completer<void>? _permissionCancel;
  Timer? _retryTimer;
  LocalProfile? _recoveryProfile;
  bool _checkingRetry = false;

  void _clearRetry() {
    _retryTimer?.cancel();
    _retryTimer = null;
    _checkingRetry = false;
  }

  void _cancelRecovery() {
    _clearRetry();
    _recovery.cancel();
    _recoveryProfile = null;
  }

  // Check again after every asynchronous preparation step. A timer or a
  // completed status read does not by itself authorize a new VPN start.
  bool get _canRecover => mounted && _foreground && _android && _autoRecovery &&
    _ready && !_storeFailed && !_writeFailed && !_resumeStatusUnconfirmed &&
    _status.state == VpnConnectionState.error && _recovery.armed &&
    _recovery.retryable(_status.message) && _recoveryProfile != null &&
    identical(_recoveryProfile, _profiles.selected) && !_offlineSample;

  void _maybeRecover() {
    if (_busy || !_canRecover || _retryTimer != null) return;
    final delay = _recovery.nextDelay(_status.message);
    if (delay == null) return;
    setState(() {
      _retryTimer = Timer(delay, () {
        if (!mounted) return;
        setState(() => _retryTimer = null);
        if (_busy || !_canRecover) return;
        unawaited(_run(_retryConnection, recovering: true));
      });
    });
  }

  Future<void> _retryConnection() async {
    setState(() => _checkingRetry = true);
    final revision = _nativeStatusRevision;
    try {
      final effective = await _effectiveProfile().timeout(const Duration(seconds: 5));
      if (!_canRecover || revision != _nativeStatusRevision || effective == null) return;
      if (!await _readActionStatus(retry: true)) return;
      if (!_canRecover || !_recovery.consume()) return;
      setState(() => _checkingRetry = false);
      // The native service checks existing consent. Never prompt on a retry.
      await _startAndReadStatus(effective);
    } catch (_) {
      if (_checkingRetry) _cancelRecovery();
      rethrow;
    } finally {
      _checkingRetry = false;
    }
  }

  // Events may overtake a platform query. Discard its result on both success
  // and failure if a newer event or cancellation arrived in the meantime.
  Future<bool> _readActionStatus({bool retry = false}) async {
    final revision = _nativeStatusRevision;
    final epoch = _foregroundEpoch;
    bool current() => mounted && epoch == _foregroundEpoch && revision == _nativeStatusRevision &&
        (!retry || _canRecover);
    try {
      final status = await _vpn.getStatus().timeout(const Duration(seconds: 5));
      if (!current()) return false;
      _applyStatus(status);
      return true;
    } catch (_) {
      if (!current()) return false;
      _cancelRecovery();
      setState(() => _resumeStatusUnconfirmed = true);
      rethrow;
    }
  }

  Future<void> _startAndReadStatus(String config) async {
    setState(_clearProbe);
    final revision = _nativeStatusRevision;
    try {
      final started = _vpn.start(config: config, name: 'TT VPN');
      await (_android ? started.timeout(const Duration(seconds: 12)) : started);
    } on TimeoutException {
      // A missed method-channel reply does not prove that the service failed.
      // Keep any newer event. Otherwise block a second launch until _run
      // obtains a fresh native snapshot, with no automatic retry.
      if (!_android) rethrow;
      if (!mounted || revision != _nativeStatusRevision) return;
      _cancelRecovery();
      setState(() {
        _resumeStatusUnconfirmed = true;
        _journal.add(DiagnosticKind.engineUnavailable);
        _message = tt('Нет ответа на запуск. Сверьте статус VPN.',
            'No start acknowledgement. Check VPN status.');
      });
      return;
    } on PlatformException catch (error) {
      // Only start_failed publishes a retryable service failure. In
      // particular, permission_required may arrive without a status event.
      if (error.code != 'start_failed') _cancelRecovery();
      rethrow;
    } catch (_) {
      _cancelRecovery();
      rethrow;
    }
    await _readActionStatus();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final wasForeground = _foreground;
    _foreground = state == AppLifecycleState.resumed;
    if (!_foreground && wasForeground && mounted) {
      setState(() {
        _foregroundEpoch++;
        _stopSubscriptionReads();
        _stopTraffic();
        _clearProbe();
      });
    } else if (_foreground && !wasForeground) {
      if (mounted && (_ready || _busy)) setState(() {
        _resumeStatusUnconfirmed = true;
        _checkDeadlineFilter(widget.now().toUtc());
      });
      _finishPermissionWait();
      unawaited(_readStatusOnResume());
      unawaited(_pollTraffic());
    }
    if (!_foreground && mounted && (_retryTimer != null || _checkingRetry ||
        _status.state == VpnConnectionState.error)) {
      setState(_cancelRecovery);
    }
    if (_foreground) unawaited(_refreshProtection());
  }
  bool _compact = false;
  bool _showAdvanced = false;
  ProbeResult? _probe;
  final Stopwatch _probeAge = Stopwatch();
  bool get _probeFresh => _probe != null && isFreshProbe(_probeAge.elapsed);
  String _probeMessage = '';
  ConnectivityProbe? _activeProbe;
  bool get _probing => _activeProbe != null;
  bool _autoProbeStarted = false;
  bool _autoProbe = false;

  void _clearProbe() {
    final old = _activeProbe;
    _activeProbe = null;
    _autoProbeStarted = false;
    _probe = null;
    _probeMessage = '';
    _probeAge.stop();
    _probeAge.reset();
    old?.cancel();
  }

  void _stopProbe() {
    if (!_probing) return;
    setState(() {
      _clearProbe();
      // Do not re-arm an explicitly cancelled check for this connection.
      _autoProbeStarted = true;
    });
  }

  AppRoutingChoice? _routing;
  bool _storeLoaded = false;
  List<InstalledApp>? _routingApps;
  bool _loadingApps = false;
  bool _appsError = false;
  int _routingRevision = 0;

  Future<List<InstalledApp>> _installedApps({bool includeIcons = false}) async {
    final raw = await _widgetChannel.invokeListMethod<Object?>('listApps', includeIcons);
    if (raw == null) throw StateError('App list unavailable');
    return raw.map((entry) {
      final app = entry as Map;
      return InstalledApp(app['package'] as String, app['label'] as String,
        icon: app['icon'] is Uint8List ? app['icon'] as Uint8List : null,
        system: app['system'] == true);
    }).toList();
  }

  Future<String?> _effectiveProfile({_TunnelSettings? draft}) async {
    final raw = _profile;
    if (raw == null || !_android) return raw;
    if (_storeFailed || _writeFailed) throw StateError('Routing storage unavailable');
    checkProfileSafety(raw);
    final configured = applyExtraNetwork(
        applyNetworkOptions(raw, draft?.network ?? _networkOptions),
        draft?.extra ?? _extraNetwork);
    final routing = draft == null ? _routing : draft.routing;
    if (routing == null) return configured;
    final installed = routing.mode == AppRoutingMode.all
      ? <String>{}
      : (await _installedApps()).map((app) => app.packageId).toSet();
    return withAppRouting(configured, routing.mode, routing.packages, installed,
      ownPackage: _appId);
  }

  bool get _canEditTunnel => mounted && _android && _ready && !_busy &&
      _foreground && _idle && !_resumeStatusUnconfirmed && !_storeFailed && !_writeFailed;

  Future<void> _editExtraNetwork() async {
    if (!_canEditTunnel || _profile == null) return;
    final choice = await Navigator.of(context).push<ExtraNetwork>(MaterialPageRoute(
      builder: (_) => ExtraNetworkPage(initial: _extraNetwork)));
    if (choice != null) await _saveTunnelSettings(extra: choice);
  }

  Future<void> _editNetworkOptions() async {
    if (!_canEditTunnel || _profile == null) return;
    final choice = await Navigator.of(context).push<NetworkOptions>(
      MaterialPageRoute(builder: (_) => NetworkOptionsPage(initial: _networkOptions)));
    if (choice != null) await _saveTunnelSettings(network: choice);
  }

  Future<void> _saveTunnelSettings({NetworkOptions? network, ExtraNetwork? extra,
      AppRoutingChoice? routing}) async {
    if (!_canEditTunnel) return;
    final selected = _profiles.selected;
    if (selected == null && routing == null) return;
    final revision = _nativeStatusRevision;
    final epoch = _foregroundEpoch;
    final draft = (network: network ?? _networkOptions, extra: extra ?? _extraNetwork,
        routing: routing ?? _routing);
    bool current() => mounted && _ready && _foreground && _idle && !_resumeStatusUnconfirmed &&
        !_writeFailed && !_storeFailed && epoch == _foregroundEpoch &&
        revision == _nativeStatusRevision && identical(selected, _profiles.selected);
    void cancelled() => _showNotice(tt('Состояние VPN изменилось. Настройки не сохранены.',
        'VPN state changed. Settings not saved.'));
    await _run(() async {
      // The widget and unrelated preference saves must only see committed
      // settings, even if the core is still validating an opt-in bypass rule.
      if (selected != null) {
        try {
          const limit = Duration(seconds: 5);
          final effective = await _effectiveProfile(draft: draft).timeout(limit);
          if (!current() || effective == null) return cancelled();
          await _vpn.checkConfig(effective).timeout(limit);
        } catch (_) {
          _showNotice(tt('Не удалось проверить настройки. Сохранены прежние параметры.',
              'Could not validate settings. Previous settings retained.'));
          return;
        }
      }
      if (!current()) return cancelled();
      try {
        if (!await _commitLibrary(_profiles.fork(), settings: draft, allowed: current)) {
          return cancelled();
        }
      } catch (_) {
        _showNotice(tt('Настройки не сохранены. Проверьте хранилище и состояние VPN.',
            'Settings not saved. Check storage and VPN status.'));
        return;
      }
      if (!mounted) return;
      if (routing != null && _tab == 1) setState(() => _tab = 0);
      _showNotice(tt('Настройки сохранены. Применятся при следующем подключении.',
          'Settings saved. They apply on the next connection.'));
    });
  }

  Future<void> _loadRoutingApps() async {
    if (!_android || _loadingApps || !mounted) return;
    setState(() { _loadingApps = true; _appsError = false; });
    try {
      final apps = await _installedApps(includeIcons: true);
      if (mounted) setState(() => _routingApps = apps);
    } catch (_) {
      if (mounted) setState(() => _appsError = true);
    } finally {
      if (mounted) setState(() => _loadingApps = false);
    }
  }

  Widget _appsTab() {
    if (!_android) return Center(child: Text(tt('Выбор приложений пока доступен только на Android.', 'App selection is currently available only on Android.')));
    if (_loadingApps && _routingApps == null) return Center(child: CircularProgressIndicator());
    if (_appsError || _routingApps == null) {
      return Center(child: OutlinedButton(onPressed: _loadingApps ? null : _loadRoutingApps,
        child: Text(tt('Загрузить список приложений', 'Load app list'))));
    }
    return AppRoutingPage(key: ValueKey(_routingRevision), apps: _routingApps!,
      initial: _routing, editable: _canEditTunnel,
      onSave: (choice) => unawaited(_saveTunnelSettings(routing: choice)));
  }

  bool _storeFailed = false;
  bool _storeChanged = false;
  bool _writeFailed = false;
  int _saveRevision = 0;
  Completer<void>? _pendingLibraryWrite;
  int _widgetRevision = 0;
  bool get _android => defaultTargetPlatform == TargetPlatform.android;
  bool get _verified => _ready && !_resumeStatusUnconfirmed && _connected && _probeFresh;

  Future<void> _restoreProfiles({bool retry = false}) async {
    if (!_android || (retry ? !_storeFailed : _storeLoaded)) return;
    try {
      final raw = await _widgetChannel.invokeMethod<String>('loadProfiles');
      if (!mounted) return;
      if (raw == null) {
        // A missing file on first launch is normal. After a read failure,
        // never turn a temporarily unavailable store into an empty one.
        if (retry) throw const FormatException('Expected an existing store');
        return;
      }
      final data = jsonDecode(raw);
      if (data is! Map || data['autoProbe'] is! bool) {
        throw const FormatException('Invalid profile storage');
      }
      // Stage the entire snapshot, including group membership and routing,
      // before exposing a profile, changing language or enabling any probes.
      final library = ProfileLibrary()..restore(data['library']);
      final sources = SubscriptionCatalog();
      if (data['subscriptions'] != null) {
        sources.restore(data['subscriptions'], library);
      } else if (data['savedSubscription'] != null) {
        // Legacy storage has no membership data. Do not guess ownership.
        sources.put(SavedSubscription.fromJson(data['savedSubscription']));
      }
      final network = NetworkOptions.fromJson(data['networkOptions']);
      final extra = ExtraNetwork.fromJson(data['extraNetwork']);
      final routing = data['appRouting'];
      AppRoutingChoice? choice;
      if (routing != null) {
        if (routing is! Map || routing['mode'] is! String ||
            routing['packages'] is! List ||
            (routing['packages'] as List).any((p) => p is! String)) {
          throw const FormatException('Invalid routing settings');
        }
        choice = AppRoutingChoice(
          AppRoutingMode.values.byName(routing['mode'] as String),
          (routing['packages'] as List).cast<String>().toSet());
      }
      final language = parseLanguage(data['language']);
      final font = parseFontSize(data['fontSize']);
      final theme = parseThemePreference(data['theme']);
      setState(() {
        _profiles.replaceFrom(library);
        _replaceSubscriptions(sources);
        _networkOptions = network;
        _extraNetwork = extra;
        _routing = choice;
        _routingRevision++;
        _autoRecovery = data['autoRecovery'] == true;
        _compact = data['compact'] == true;
        _showAdvanced = data['advanced'] == true;
        // Never opt users of older builds into the external IP check.
        _autoProbe = data['autoProbePolicy'] == 3 && data['autoProbe'] == true;
        _storeFailed = false;
        _storeChanged = false;
        _smartHistory.clear();
        _writeFailed = false;
      });
      appLanguage.value = language;
      appFontSize.value = font;
      widget.themePreference.value = theme;
    } catch (_) {
      if (mounted) setState(() => _storeFailed = true);
    } finally {
      _storeLoaded = true;
    }
  }

  Future<void> _saveProfiles({bool reset = false, ProfileLibrary? staged,
      SubscriptionCatalog? stagedSources, _TunnelSettings? settings}) async {
    // Preference changes can arrive while a native write is in flight. Encode
    // them against the committed library, never the pre-commit snapshot.
    while (_pendingLibraryWrite != null) {
      if (staged != null) throw StateError('Concurrent library change');
      await _pendingLibraryWrite!.future;
      if (!mounted) return;
    }
    if (!_android || !_storeLoaded || (_storeFailed && !reset)) {
      if (staged != null) throw StateError('Storage unavailable');
      return;
    }
    if (reset && (staged == null || staged.items.isNotEmpty ||
        stagedSources == null || stagedSources.sources.isNotEmpty)) {
      throw StateError('Invalid reset');
    }
    if (settings != null && (staged == null || reset)) {
      throw StateError('Tunnel settings require a staged library');
    }
    if (staged != null) _pendingLibraryWrite = Completer<void>();
    final revision = ++_saveRevision;
    try {
      final routing = settings == null ? _routing : settings.routing;
      final encoded = jsonEncode({
        'library': (staged ?? _profiles).snapshot(), 'autoProbe': _autoProbe, 'autoProbePolicy': 3,
        'compact': _compact, 'advanced': _showAdvanced, 'autoRecovery': _autoRecovery,
        'theme': widget.themePreference.value.name,
        'fontSize': appFontSize.value.name,
        'language': appLanguage.value.name,
        'networkOptions': (reset ? const NetworkOptions() : settings?.network ?? _networkOptions).toJson(),
        'extraNetwork': (reset ? const ExtraNetwork() : settings?.extra ?? _extraNetwork).toJson(),
        'subscriptions': (stagedSources ?? _subscriptions).snapshot(staged ?? _profiles),
        if (!reset && routing != null) 'appRouting': {
          'mode': routing.mode.name, 'packages': routing.packages.toList(),
        },
      });
      if (utf8.encode(encoded).length > ProfileLibrary.maxSnapshotBytes) {
        throw StateError('Encrypted snapshot budget exceeded');
      }
      final method = reset && _storeFailed ? 'resetUnreadableProfiles' : 'saveProfiles';
      final saved = await _widgetChannel.invokeMethod<bool>(method, encoded);
      if (saved != true) throw StateError('Profile storage unavailable');
      if (staged != null) {
        if (revision != _saveRevision) throw StateError('Data changed during restore');
        if (mounted) setState(() {
          _profiles.replaceFrom(staged);
          if (stagedSources != null) _replaceSubscriptions(stagedSources);
          if (settings != null) {
            _networkOptions = settings.network;
            _extraNetwork = settings.extra;
            if (!identical(_routing, settings.routing)) _routingRevision++;
            _routing = settings.routing;
            _smartHistory.clear();
          }
          if (reset) _clearLocalOptions();
        });
      }
      if (mounted && revision == _saveRevision && (reset || _writeFailed)) {
        setState(() {
          if (reset) _storeFailed = false;
          _writeFailed = false;
        });
        unawaited(_syncWidgetProfile());
      }
    } catch (error) {
      if (error is PlatformException && error.code == 'profile_changed') {
        // A blind retry could replace a newer snapshot. Read it first,
        // including after an unconfirmed native commit.
        if (mounted) {
          setState(() {
            _storeChanged = _storeFailed = true;
            _writeFailed = false;
            _clearProbe();
            _cancelRecovery();
            _stopSubscriptionReads();
          });
          unawaited(_syncWidgetProfile());
        }
        if (staged != null) rethrow;
        return;
      }
      if (staged != null) rethrow;
      if (mounted && revision == _saveRevision) {
        setState(() {
          _writeFailed = true;
          _cancelRecovery();
          _message = tt('Изменения не сохранены. Повторите запись.', 'Changes are unsaved. Retry saving.');
        });
        unawaited(_syncWidgetProfile());
      }
    } finally {
      if (staged != null) {
        final pending = _pendingLibraryWrite!;
        _pendingLibraryWrite = null;
        pending.complete();
      }
    }
  }

  void _maybeAutoProbe() {
    if (!mounted || !_foreground || !_autoProbe || !_ready || _storeFailed || !_connected || _resumeStatusUnconfirmed ||
        _busy || _probing || _autoProbeStarted) return;
    _autoProbeStarted = true;
    unawaited(_checkInternet(automatic: true));
  }

  Timer? _timer;
  final Stopwatch _elapsed = Stopwatch();
  bool get _connected => _status.state == VpnConnectionState.connected;

  Future<void> _syncWidgetProfile() async {
    if (defaultTargetPlatform != TargetPlatform.android) return;
    final revision = ++_widgetRevision;
    try {
      final effective = _ready && !_writeFailed && !_offlineSample ? await _effectiveProfile() : null;
      if (!mounted || revision != _widgetRevision) return;
      await _widgetChannel.invokeMethod<bool>('selectProfile', effective);
    } catch (_) {
      if (!mounted || revision != _widgetRevision) return;
      try { await _widgetChannel.invokeMethod<bool>('selectProfile', null); } catch (_) {}
      // An unavailable or invalid routing policy must never stage an unrestricted VPN.
    }
  }

  int? _checkingForeground;
  Future<void> _readStatusOnResume() async {
    if (!mounted || !_foreground || !_ready || _busy) return;
    final epoch = _foregroundEpoch;
    if (_checkingForeground == epoch) return;
    _checkingForeground = epoch;
    final revision = _nativeStatusRevision;
    bool current() => mounted && _foreground && _ready && !_busy &&
        epoch == _foregroundEpoch && revision == _nativeStatusRevision;
    try {
      final status = await _vpn.getStatus().timeout(const Duration(seconds: 5));
      if (!current()) return;
      _applyStatus(status);
      _maybeRefreshSubscription();
    } catch (_) {
      if (!current()) return;
      setState(() {
        _resumeStatusUnconfirmed = true;
        _journal.add(DiagnosticKind.engineUnavailable);
      });
    } finally {
      if (_checkingForeground == epoch) _checkingForeground = null;
    }
  }

  void _applyStatus(VpnStatus value) {
    if (!mounted) return;
    _nativeStatusRevision++;
    _cancelPermissionRequest();
    // A stop can emit both disconnecting and disconnected before its Future
    // returns. Any other state supersedes that pending handoff.
    if (value.state != VpnConnectionState.disconnecting &&
        value.state != VpnConnectionState.disconnected) {
      _lastStopConflict = _nativeStatusRevision;
    }
    _resumeStatusUnconfirmed = false;
    if (value.state == VpnConnectionState.disconnected ||
        (value.state == VpnConnectionState.error &&
         (!_foreground || !_recovery.retryable(value.message)))) {
      _cancelRecovery();
    } else if (value.state != VpnConnectionState.error) {
      // An active native handoff supersedes any previous retry countdown.
      _clearRetry();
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
        _clearProbe();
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
    if (profile == null) return tt('Профиль не выбран', 'No profile selected');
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
    if (types.length != 1) return tt('Мультипротокольный профиль', 'Multi-protocol profile');
    return switch (types.first) {
      'hysteria2' => 'Hysteria 2', 'vless' => 'VLESS',
      'wireguard' => 'WireGuard', _ => 'Shadowsocks',
    };
  }
  bool get _active => _status.state == VpnConnectionState.connected ||
      _status.state == VpnConnectionState.connecting;
  bool get _idle => _status.state == VpnConnectionState.disconnected ||
      _status.state == VpnConnectionState.error;

  bool get _canManageSubscriptions => mounted && _ready && !_storeFailed && (_idle || _connected);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _foreground = WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
    var previous = widget.now().toUtc();
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (!mounted || !_foreground) return;
      // Reuse the connection clock. An idle client only needs a new frame
      // at a warning boundary. No fetch, storage write or VPN action.
      final now = widget.now().toUtc();
      if (_connected || _subscriptions.deadlinesChanged(previous, now)) {
        setState(() => _checkDeadlineFilter(now));
      }
      previous = now;
      if (_connected) unawaited(_pollTraffic());
    });
    unawaited(_run(_initialize).then((_) { if (mounted) _maybeRefreshSubscription(); }));
  }

  Future<void> _run(Future<void> Function() task, {bool recovering = false, bool metadataOnly = false}) async {
    if (_busy || !mounted) return;
    // Opening import, export or a subscription does not end an active
    // session. Explicit stop and switch disarm it before the native stop.
    if (!recovering && !metadataOnly && !_active) _cancelRecovery();
    setState(() { _busy = true; _message = ''; });
    try {
      await task();
    } on FormatException {
      if (mounted) setState(() => _message = tt(
        'Проверьте формат профиля, TLS, локальные службы и маршрут по умолчанию.',
        'Check the profile format, TLS, local services and default route.'));
    } catch (_) {
      if (mounted) setState(() {
        _message = tt('Операция не выполнена. Проверьте разрешения, профиль и сборку.', 'Operation failed. Check permissions, profile and build.');
      });
    } finally {
      if (mounted) {
        setState(() => _busy = false);
        if (_resumeStatusUnconfirmed && _foreground) unawaited(_readStatusOnResume());
        if (!metadataOnly) unawaited(_syncWidgetProfile());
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
      applicationId: _appId,
      appGroup: group.isEmpty ? null : group,
      providerBundleIdentifier: provider.isEmpty ? null : provider,
      notificationTitle: 'TT VPN',
    );
    var streamFailed = false;
    _events = _vpn.status.listen((value) {
      // An unsolicited event supersedes the revision captured at download.
      // The refresh's own final status read does not come through this listener.
      _stopSubscriptionReads();
      _applyStatus(value);
    }, onError: (Object _) {
      if (mounted) setState(() {
        streamFailed = true;
        _stopSubscriptionReads();
        _nativeStatusRevision++;
        _cancelPermissionRequest();
        _ready = false;
        _cancelRecovery();
        _protectionRequest++;
        _systemAlwaysOn = null;
        _systemLockdown = null;
        _journal.add(DiagnosticKind.engineUnavailable);
        _clearProbe();
        _elapsed.stop();
        _message = tt('Состояние VPN неизвестно. Повторите проверку.', 'VPN status unknown. Check again.');
      });
      unawaited(_syncWidgetProfile());
    });
    await _restoreProfiles();
    final core = await _vpn.getVersion();
    await _readActionStatus();
    if (mounted && !streamFailed) {
      setState(() { _core = core; _ready = true; });
      unawaited(_syncWidgetProfile());
    }
  }

  Future<T?> _privateDialog<T>(WidgetBuilder builder) async {
    if (_android && await _widgetChannel.invokeMethod<bool>('protectScreen', true) != true) {
      throw StateError('Secure screen unavailable');
    }
    try {
      if (!mounted) return null;
      final route = DialogRoute<T>(context: context, builder: builder);
      final result = await Navigator.of(context, rootNavigator: true).push(route);
      // Keep Android's secure flag through the entire dismissal animation.
      await route.completed;
      return result;
    } finally {
      if (_android) await _widgetChannel.invokeMethod<bool>('protectScreen', false);
    }
  }

  // Persist the entire candidate before publishing any change to the library.
  Future<bool> _commitLibrary(ProfileLibrary staged, {SubscriptionCatalog? sources,
      bool reset = false, bool Function()? allowed, _TunnelSettings? settings,
      VoidCallback? beforeWrite}) async {
    final revision = _nativeStatusRevision;
    final epoch = _foregroundEpoch;
    final save = _saveRevision;
    bool current() => mounted && _ready && (reset || !_storeFailed) &&
        _idle && _foreground && epoch == _foregroundEpoch && !_writeFailed && save == _saveRevision &&
        revision == _nativeStatusRevision && (allowed == null || allowed());
    if (!current()) return false;
    if (!_android) {
      setState(() {
        _profiles.replaceFrom(staged);
        if (sources != null) _replaceSubscriptions(sources);
        if (reset) _clearLocalOptions();
      });
      return true;
    }
    _widgetRevision++;
    if (await _widgetChannel.invokeMethod<bool>('selectProfile', null) != true) {
      throw StateError('Could not pause widget');
    }
    if (!current()) return false;
    final status = await _vpn.getStatus().timeout(const Duration(seconds: 5));
    if (!current()) return false;
    _applyStatus(status);
    if (!_idle || !_ready) return false;
    beforeWrite?.call();
    await _saveProfiles(staged: staged, stagedSources: sources, reset: reset, settings: settings);
    return true;
  }

  bool get _trialBuild => _android && _appId == 'com.ttvpn.platform.preview55';
  bool get _canPair => _trialBuild &&
      _canManageSubscriptions && _idle && _foreground && !_writeFailed && !_resumeStatusUnconfirmed;

  Future<void> _tryOffline() async {
    if (!_canPair) return;
    if (await _acceptBatch(TrialPreview.offlineSample(), demo: true) && mounted) {
      setState(() => _tab = 0);
    }
  }

  Future<void> _pairTrial() async {
    if (!_canPair) return;
    final save = _saveRevision;
    final status = _nativeStatusRevision;
    bool current() => _canPair && save == _saveRevision && status == _nativeStatusRevision;
    try {
      final staged = await _privateDialog<ProfileLibrary>((_) => PairingDialog(
        existing: _profiles.items.length,
        stage: (preview) async {
          for (final item in preview.profiles) {
            if (!current()) throw StateError('State changed');
            await _vpn.checkConfig(item.config).timeout(const Duration(seconds: 5));
          }
          if (!current()) throw StateError('State changed');
          return _profiles.fork()..addBatch(preview.profiles);
        },
      ));
      if (!mounted || staged == null) return;
      if (!current() || !await _commitLibrary(staged)) {
        _showNotice(tt('Состояние изменилось. Импорт отменён.', 'State changed. Import cancelled.'));
        return;
      }
      _showNotice(tt('Тестовые серверы добавлены. VPN не запускался.',
          'Demo servers added. VPN was not started.'));
    } catch (_) {
      _showNotice(tt('Не удалось завершить импорт. Проверьте хранилище и состояние VPN.',
          'Import failed. Check storage and VPN status.'));
    }
  }

  Future<void> _portableBackup({required bool create}) async {
    if (!_android || !_canManageSubscriptions || !_idle || _writeFailed) return;
    if (await _widgetChannel.invokeMethod<bool>('backupSupported') != true) {
      _showNotice(tt('Для зашифрованных копий нужен Android 8 или новее.',
        'Encrypted backups require Android 8 or later.'));
      return;
    }
    if (!mounted) return;
    Uint8List? plain;
    try {
      Uint8List? sealed;
      if (!create) {
        final file = await openFile();
        if (file == null || !mounted) return;
        if (await file.length() > backupLimit + backupOverhead) {
          throw const FormatException('Backup too large');
        }
        sealed = await file.readAsBytes();
        if (!looksLikeBackup(sealed)) {
          _showNotice(tt('Выберите зашифрованный файл TT VPN с расширением .ttvpn.',
            'Choose a TT VPN encrypted .ttvpn file.'));
          return;
        }
      }
      if (!mounted || !_idle) return;
      final password = await _privateDialog<String>((_) => BackupPrompt(creating: create));
      if (password == null || !mounted || !_idle) return;
      if (create) {
        plain = backupPayload(_profiles, _subscriptions);
        final data = await _widgetChannel.invokeMethod<Uint8List>('sealBackup',
            {'data': plain, 'password': password});
        if (data == null || !looksLikeBackup(data)) throw StateError('Backup encryption failed');
        if (!mounted || !_foreground) return;
        await _writeDocument('exportBackup', 'TT-VPN.ttvpn', data);
        return;
      }
      final epoch = _foregroundEpoch;
      final status = _nativeStatusRevision;
      final save = _saveRevision;
      bool current() => _canManageSubscriptions && _idle && _foreground &&
          !_writeFailed && epoch == _foregroundEpoch &&
          status == _nativeStatusRevision && save == _saveRevision;
      void interrupted() => _showNotice(tt(
          'Состояние изменилось. Восстановление отменено.',
          'State changed. Restore cancelled.'));
      if (!current()) return;
      plain = await _widgetChannel.invokeMethod<Uint8List>('openBackup',
          {'data': sealed, 'password': password});
      if (plain == null) throw StateError('Decryption failed');
      if (!current()) return interrupted();
      final merge = stageBackup(plain, _profiles, _subscriptions);
      // The preview and native configuration checks need no raw backup bytes.
      clearBackupBytes(plain);
      plain = null;
      if (!merge.hasChanges) {
        _showNotice(tt('Все данные копии уже сохранены. Изменений нет.',
            'Backup already merged. Nothing changed.'));
        return;
      }
      for (final item in merge.imported) {
        if (!current()) return interrupted();
        try {
          await _vpn.checkConfig(item.config).timeout(const Duration(seconds: 5));
        } on TimeoutException {
          _showNotice(tt('Проверка заняла слишком много времени. Восстановление отменено.',
              'Validation timed out. Restore cancelled.'));
          return;
        }
      }
      if (!mounted) return;
      if (!current()) return interrupted();
      final confirmed = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
        title: Text(tt('Восстановить копию?', 'Restore backup?')),
        content: SingleChildScrollView(child: Text(tt(
          'Новых серверов ${merge.addedProfiles}, подписок ${merge.addedSources}.\n'
          'Уже в библиотеке — ${merge.existingProfiles}.\n'
          'Новых отметок в избранном — ${merge.addedFavorites}.\n\n'
          'Текущий выбор и настройки сохранятся. Автообновление новых подписок выключено.',
          'New servers ${merge.addedProfiles}, subscriptions ${merge.addedSources}.\n'
          'Already in library — ${merge.existingProfiles}.\n'
          'New favorites — ${merge.addedFavorites}.\n\n'
          'Local selection and settings stay unchanged. New sources have auto-refresh off.'))),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tt('Отмена', 'Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(tt('Восстановить', 'Restore'))),
        ]));
      if (confirmed != true) return;
      if (!current() || !await _commitLibrary(merge.library, sources: merge.sources)) {
        return interrupted();
      }
      if (mounted) _showNotice(tt('Копия восстановлена. Подключение только вручную.',
          'Backup restored. Connect manually when ready.'));
    } on PlatformException catch (error) {
      if (mounted) _showNotice(error.code == 'backup_failed' && !create
          ? tt('Неверный пароль или файл повреждён.', 'Wrong password or damaged backup.')
          : tt('Не удалось завершить операцию с копией.', 'Backup operation failed.'));
    } catch (_) {
      if (mounted) _showNotice(tt('Проверьте файл, совместимость профилей и свободное место.',
          'Check file, profile compatibility and available storage.'));
    } finally {
      if (plain != null) clearBackupBytes(plain);
    }
  }

  Future<void> _import() async {
    if (!_canManageSubscriptions) return;
    final file = await openFile(acceptedTypeGroups: const [
      XTypeGroup(label: 'TT VPN', extensions: ['json', 'txt'],
        mimeTypes: ['application/json', 'text/plain', 'application/octet-stream'],
        uniformTypeIdentifiers: ['public.json', 'public.plain-text']),
    ]);
    if (file == null) return;
    if (await file.length() > ProfileLibrary.maxLibraryBytes) {
      throw const FormatException('Profile is too large');
    }
    final raw = await file.readAsString();
    if (!_canManageSubscriptions) return;
    final backup = decodeLibraryExport(raw);
    if (backup != null) {
      await _acceptBatch(backup);
      return;
    }
    await _importServerText(raw);
  }

  Future<bool> _confirmExport() async {
    if (!_foreground) return false;
    final epoch = _foregroundEpoch;
    final confirmed = await showDialog<bool>(
      context: context, builder: (context) => AlertDialog(
        scrollable: true,
        insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
        title: Text(tt('Экспорт данных доступа', 'Export access credentials')),
        content: Text(tt('JSON и ссылки могут содержать пароли и токены. Экспорт не шифруется. Передавайте только доверенным получателям, если поставщик разрешает экспорт.',
          'JSON and URLs may contain passwords and tokens. Exports are not encrypted. Share only with trusted recipients when your provider permits export.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tt('Отмена', 'Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(tt('Продолжить', 'Continue'))),
        ],
      ));
    if (confirmed != true || !mounted || _storeFailed) return false;
    if (!_foreground || _foregroundEpoch != epoch) {
      _showNotice(tt('Экспорт отменён после выхода из приложения. Подтвердите заново.',
          'Export cancelled after leaving the app. Please confirm again.'));
      return false;
    }
    return true;
  }

  Future<void> _copyExport(String value) async {
    if (!mounted || _storeFailed || !await _confirmExport() || !mounted) return;
    if (_android) {
      await _widgetChannel.invokeMethod<bool>('copySensitive', value);
    } else {
      await Clipboard.setData(ClipboardData(text: value));
    }
    if (mounted) setState(() => _message = tt('Скопировано. Удалите секретные данные из буфера после использования.',
      'Copied. Clear credentials from the clipboard after use.'));
  }

  Future<void> _showExportQr(String value) async {
    if (utf8.encode(value).length > 2200) {
      if (mounted) setState(() => _message = tt('Конфигурация слишком большая для QR-кода. Используйте JSON.',
        'Configuration too large for QR. Use JSON.'));
      return;
    }
    if (!mounted || _storeFailed || !await _confirmExport() || !mounted) return;
    await _privateDialog<void>((context) => AlertDialog(
      title: Text(tt('QR-код для импорта', 'Import QR code')),
      content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, children: [
        QrImageView(data: value, size: 248, backgroundColor: Colors.white,
          errorCorrectionLevel: QrErrorCorrectLevel.L,
          errorStateBuilder: (context, error) => Text(tt('QR-код недоступен.', 'QR unavailable.'))),
        Text(tt('Содержит секретные данные. Не публикуйте.', 'Contains credentials. Do not publish.')),
      ])),
      actions: [TextButton(onPressed: () => Navigator.pop(context), child: Text(tt('Закрыть', 'Close')))],
    ));
  }

  Future<void> _shareExport(String value) async {
    if (!_android || !mounted || _storeFailed || !await _confirmExport() || !mounted) return;
    await _widgetChannel.invokeMethod<bool>('shareSensitive', value);
  }

  Future<void> _saveExport(String data, String name) async {
    if (!_android || !mounted || _storeFailed || !await _confirmExport() || !mounted) return;
    await _writeDocument('exportJson', name, data);
  }

  Future<void> _writeDocument(String method, String name, Object data) async {
    try {
      final saved = await _widgetChannel.invokeMethod<bool>(method, {'name': name, 'data': data});
      if (!mounted || saved == false) return; // User cancelled the picker.
      if (saved != true) throw PlatformException(code: 'export_unverified');
      _showNotice(method == 'exportBackup'
          ? tt('Зашифрованная копия сохранена и проверена. Сохраните пароль отдельно.',
              'Encrypted backup saved and verified. Keep your password separately.')
          : tt('Файл JSON сохранён и проверен. Он не зашифрован.',
              'JSON file saved and verified. It is not encrypted.'));
    } on PlatformException catch (error) {
      // Never display provider details, document paths or file contents.
      _showNotice(switch (error.code) {
        'export_mismatch' => tt(
          'Содержимое файла не совпало. Сохраните его заново в другой папке. Не удаляйте оригинал.',
          'File contents differ. Save again in another folder. Keep the original.'),
        'export_unverified' => tt(
          'Не удалось проверить файл. Не удаляйте оригинал. Попробуйте сохранить в «Загрузки».',
          'Could not verify the file. Keep the original. Try saving to Downloads.'),
        _ => tt('Не удалось записать файл. Проверьте свободное место и выберите другую папку.',
          'Could not write the file. Check free space and choose another folder.'),
      });
    }
  }

  Future<void> _manualProfile() => _promptServerInput(subscription: false);
  Future<void> _importSubscription() => _promptServerInput(subscription: true);

  Future<void> _promptServerInput({required bool subscription, bool emptyClipboard = false}) async {
    if (!_canManageSubscriptions) return;
    String entered = '';
    final raw = await _privateDialog<String>((context) => AlertDialog(
      scrollable: true,
      title: Text(subscription ? tt('Ссылка или JSON', 'Link or JSON') : tt('Добавить сервер', 'Add server')),
      content: Column(mainAxisSize: MainAxisSize.min, children: [
        if (emptyClipboard) ...[
          Text(tt('Буфер пуст или недоступен. Удерживайте поле и выберите «Вставить».',
            'Clipboard empty or unavailable. Long-press the field and choose Paste.')),
          const SizedBox(height: 12),
        ] else if (subscription) ...[
          Text(tt('Вставьте HTTPS-ссылку на подписку или JSON. Перед добавлением вы увидите список серверов. Не передавайте данные другим.',
            'Paste a subscription HTTPS link or JSON. Review the servers before adding them. Keep these details private.')),
          const SizedBox(height: 12),
        ],
        TextField(obscureText: true, autocorrect: false, enableSuggestions: false,
          enableIMEPersonalizedLearning: false, keyboardType: TextInputType.visiblePassword,
          onChanged: (value) => entered = value,
          decoration: InputDecoration(labelText: subscription
            ? tt('HTTPS-ссылка или JSON', 'HTTPS link or JSON') : 'HTTPS / VLESS / Hysteria 2 / JSON')),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tt('Отмена', 'Cancel'))),
        FilledButton(onPressed: () => Navigator.pop(context, entered), child: Text(tt('Далее', 'Next'))),
      ]));
    entered = '';
    if (raw == null || raw.trim().isEmpty || !_canManageSubscriptions || !_foreground) return;
    // Reject oversized pasted values intact. Truncating a link in the field
    // could send an unintended request to a different resource.
    if (raw.length > 1024 * 1024 || utf8.encode(raw).length > 1024 * 1024) {
      _showNotice(tt('Текст больше 1 МиБ. Для большого списка используйте импорт файла.',
          'Text exceeds 1 MiB. Use file import for a large list.'));
      return;
    }
    await _importServerText(raw);
  }

  Future<void> _pasteJson() async {
    await _pasteSubscription();
  }

  Future<void> _importSingleJson(String input) async {
    if (!_canManageSubscriptions) return;
    ClipboardProfile parsed;
    try {
      parsed = parseClipboardProfile(input);
    } on FormatException catch (error) {
      // Only fixed messages may be displayed; JSON parser errors can contain credentials.
      final messages = <String, String>{
        'Invalid JSON': tt('В буфере не JSON. Скопируйте JSON выбранного сервера в Happ.', 'Clipboard does not contain JSON. Copy the selected server JSON from Happ.'),
        'Expected an object': tt('Нужен один JSON-профиль сервера, а не список.', 'One server JSON profile is required, not a list.'),
        'Missing outbounds': tt('В JSON отсутствует список исходящих подключений.', 'JSON is missing its outbound list.'),
        'Expected one remote server': tt('Нужен профиль с одним VPN-сервером.', 'A profile with one VPN server is required.'),
        'Unsupported Xray protocol': tt('Поддерживаются Hysteria 2 и VLESS TCP / REALITY.', 'Hysteria 2 and VLESS TCP / REALITY are supported.'),
        'Unsupported VLESS settings': tt('Дополнительные параметры VLESS не поддерживаются.', 'Additional VLESS options are unsupported.'),
        'Unsupported REALITY settings': tt('Неподдерживаемые параметры REALITY.', 'Unsupported REALITY options.'),
        'Unsupported Hysteria or TLS configuration': tt('Неподдерживаемые параметры Hysteria 2 или TLS.', 'Unsupported Hysteria 2 or TLS options.'),
        'Additional TLS settings not supported': tt('Дополнительные параметры TLS не поддерживаются.', 'Additional TLS options are unsupported.'),
        'Unsupported QUIC options': tt('Дополнительные параметры QUIC не поддерживаются.', 'Additional QUIC options are unsupported.'),
        'Additional transport settings not supported': tt('Дополнительные параметры транспорта не поддерживаются.', 'Additional transport options are unsupported.'),
        'Additional proxy settings not supported': tt('Дополнительные параметры прокси не поддерживаются.', 'Additional proxy options are unsupported.'),
        'Missing required connection field': tt('Отсутствует обязательный параметр подключения.', 'A required connection field is missing.'),
        'Invalid server port': tt('Неверный порт сервера.', 'Invalid server port.'),
        'Unsupported ALPN': tt('Неподдерживаемый ALPN.', 'Unsupported ALPN.'),
        'Profile is too large': tt('Размер JSON превышает 1 МБ.', 'JSON exceeds 1 MB.'),
      };
      if (mounted) _showNotice(messages[error.message] ??
        tt('Неподдерживаемая структура JSON. Выберите один профиль Hysteria 2 или VLESS TCP / REALITY.', 'Unsupported JSON structure. Select one Hysteria 2 or VLESS TCP / REALITY profile.'));
      return;
    } catch (_) {
      if (mounted) _showNotice(tt('Не удалось прочитать профиль.', 'Could not read the profile.'));
      return;
    }
    await _acceptBatch(SubscriptionBatch([parsed], 0));
  }

  Future<bool> _acceptBatch(SubscriptionBatch batch,
      {void Function(List<LocalProfile>)? onAccepted, bool demo = false}) async {
    if (!_canManageSubscriptions || _writeFailed) return false;
    final selectedBefore = _profiles.selected;
    final save = _saveRevision;
    final revision = _nativeStatusRevision;
    final epoch = _foregroundEpoch;
    bool current() => _canManageSubscriptions && !_writeFailed && save == _saveRevision &&
        epoch == _foregroundEpoch && (!demo || _canPair) &&
        revision == _nativeStatusRevision && identical(selectedBefore, _profiles.selected);
    if (batch.profiles.isEmpty) {
      _showNotice(tt('Совместимые серверы не найдены. Проверьте протокол и формат ссылки или JSON.', 'No compatible servers found. Check the protocol and link or JSON format.'));
      return false;
    }
    final accepted = <LocalProfile>[];
    var skipped = batch.skipped;
    for (final profile in batch.profiles) {
      if (!current()) return false;
      try {
        checkProfileSafety(profile.config);
        await _vpn.checkConfig(profile.config).timeout(const Duration(seconds: 5));
        accepted.add(LocalProfile(profile.label, profile.config));
      } on TimeoutException {
        _showNotice(tt('Проверка заняла слишком много времени. Импорт отменён.',
            'Validation timed out. Import cancelled.'));
        return false;
      } catch (_) {
        skipped++;
      }
    }
    if (!current()) return false;
    if (accepted.isEmpty) {
      _showNotice(tt('Профили не прошли проверку совместимости или безопасности. Проверьте TLS, локальные службы и маршрут по умолчанию.', 'No profile passed validation. Check TLS, local services and the default route.'));
      return false;
    }
    final staged = _profiles.fork();
    final int added;
    try {
      added = staged.addBatch(accepted);
    } on StateError {
      setState(() => _message = tt('Достигнут лимит библиотеки: до 200 профилей или 25 МиБ. Освободите место.', 'Library limit reached: up to 200 profiles or 25 MiB. Free up space.'));
      return false;
    }
    final acceptedConfigs = accepted.map((p) => p.config).toSet();
    List<LocalProfile> matched() => _profiles.items.where((p) => acceptedConfigs.contains(p.config)).toList();
    if (added == 0) {
      onAccepted?.call(matched());
      _showNotice(tt('Все совместимые профили уже добавлены. Пропущено: $skipped.', 'All compatible profiles are already added. Skipped: $skipped.'));
      return true;
    }
    final confirmed = await showDialog<bool>(context: context,
      builder: (context) => AlertDialog(
        insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
        title: Text(tt('Импорт серверов', 'Import servers')),
        content: SingleChildScrollView(child: Column(
          mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tt('Новых серверов $added', 'New servers $added')),
          if (skipped > 0) Text(tt('Пропущено несовместимых $skipped', 'Incompatible entries skipped $skipped')),
          if (demo)
            Text(tt('Учебные адреса не подключаются к VPN. Подписка не создаётся. Прежние профили останутся.',
                'Sample addresses cannot connect to VPN. No subscription will be created. Existing profiles are kept.'))
          else Text(tt('Профили Xray преобразуются с упрощённой маршрутизацией. Исходные исключения и DNS могут отличаться. Подключение только вручную.', 'Xray profiles use simplified routing after conversion. Original exclusions and DNS may differ. Connection is manual.')),
          const SizedBox(height: 8),
          for (final profile in staged.items.where((item) =>
              !_profiles.items.any((old) => old.config == item.config)))
            Text(profile.label),
        ])),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tt('Отмена', 'Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(tt('Добавить', 'Add'))),
        ]));
    if (confirmed != true) return false;
    if (!current() || !_foreground) {
      _importInterrupted();
      return false;
    }
    if (selectedBefore != null && !identical(staged.selected, selectedBefore)) return false;
    if (_connected && selectedBefore == null) return false;
    try {
      if (_connected) {
        // Adding to a running session must not change its selected profile.
        if (_android) {
          await _saveProfiles(staged: staged);
        } else {
          setState(() => _profiles.replaceFrom(staged));
        }
      } else if (!await _commitLibrary(staged)) {
        _showNotice(tt('Состояние изменилось. Импорт отменён.', 'State changed. Import cancelled.'));
        return false;
      }
    } catch (_) {
      _showNotice(tt('Серверы не добавлены. Проверьте хранилище и состояние VPN.',
          'Servers not added. Check storage and VPN status.'));
      return false;
    }
    if (!mounted) return false;
    onAccepted?.call(matched());
    _showNotice(demo ? tt('Демосерверы добавлены. Это пример без подключения.',
        'Sample servers added. This demo is offline.') :
        tt('Добавлено: $added. Пропущено: $skipped. Выберите сервер для подключения.', 'Added: $added. Skipped: $skipped. Select a server to connect.'));
    return true;
  }

  void _showNotice(String message) {
    if (!mounted) return;
    setState(() => _message = message);
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _pasteSubscription() async {
    if (!_canManageSubscriptions) return;
    String? input;
    try { input = (await Clipboard.getData(Clipboard.kTextPlain))?.text; } catch (_) {}
    if (!_canManageSubscriptions) return;
    if (input == null || input.trim().isEmpty) {
      return _promptServerInput(subscription: false, emptyClipboard: true);
    }
    await _importServerText(input);
  }

  Future<void> _importServerText(String raw) async {
    if (!_canManageSubscriptions) return;
    final input = raw.trim().replaceFirst(RegExp(r'^\uFEFF'), '').trim();
    if (input.toLowerCase().startsWith('https:')) {
      if (input.length > 4096) {
        _showNotice(tt('Ссылка длиннее 4096 символов. Запрос не отправлен.',
            'The link exceeds 4096 characters. No request was sent.'));
        return;
      }
      final Uri uri;
      try { uri = validateSubscriptionUrl(input); }
      catch (_) {
        _showNotice(tt('Нужна корректная HTTPS-ссылка подписки на порту 443.',
          'A valid HTTPS subscription URL on port 443 is required.'));
        return;
      }
      await _importSubscriptionUrl(uri);
      return;
    }
    if (input.toLowerCase().startsWith('happ:')) {
      _showNotice(tt('Защищённые ссылки Happ пока не поддерживаются. Получите обычную HTTPS-подписку у поставщика.',
        'Protected Happ links are not supported. Obtain a standard HTTPS subscription URL from your provider.'));
      return;
    }
    final SubscriptionBatch batch;
    try { batch = decodeLibraryExport(input) ?? parseSubscriptionBatch(input); }
    catch (_) {
      if (mounted) _showNotice(tt('Формат списка серверов не поддерживается.', 'Unsupported server list format.'));
      return;
    }
    if (batch.profiles.isEmpty && input.startsWith('{')) {
      await _importSingleJson(input);
      return;
    }
    await _acceptBatch(batch);
  }

  Future<void> _scanQr() async {
    if (!_android || !_canManageSubscriptions) return;
    final raw = await Navigator.of(context).push<String>(
      MaterialPageRoute(builder: (_) => const QrScannerPage()));
    if (raw == null || !_canManageSubscriptions) return;
    final QrImport parsed;
    try {
      parsed = parseQrImport(raw);
    } catch (_) {
      if (mounted) setState(() => _message = tt(
        'QR-код не содержит поддерживаемую подписку или профиль.',
        'QR code does not contain a supported subscription or profile.'));
      return;
    }
    if (parsed.url != null) {
      await _importSubscriptionUrl(parsed.url!);
    } else {
      await _acceptBatch(parsed.batch!);
    }
  }

  String _subscriptionHint(SubscriptionIssue issue) => switch (issue) {
    SubscriptionIssue.access => tt(
      'Доступ к списку закрыт. Проверьте ссылку и статус подписки в кабинете. После продления дождитесь активации.',
      'Access denied. Check the link and subscription status in your account. After renewal, wait for activation.'),
    SubscriptionIssue.missing => tt('Список не найден. Запросите актуальную ссылку у поставщика.',
      'List not found. Ask your provider for a current link.'),
    SubscriptionIssue.rateLimited => tt('Слишком много запросов. Подождите перед следующей попыткой.',
      'Too many requests. Wait before trying again.'),
    SubscriptionIssue.unavailable => tt('Поставщик временно недоступен. Повторите позже.',
      'Provider temporarily unavailable. Try again later.'),
  };

  // Each decision belongs to one foreground visit and one library snapshot.
  // Capture a fresh guard after a successful import before offering URL storage.
  bool Function() _subscriptionGuard() {
    final epoch = _foregroundEpoch, save = _saveRevision, status = _nativeStatusRevision;
    return () => _canManageSubscriptions && _foreground && !_writeFailed &&
        epoch == _foregroundEpoch && save == _saveRevision && status == _nativeStatusRevision;
  }

  void _importInterrupted() {
    if (!_canManageSubscriptions || _writeFailed) return;
    final message = tt('Импорт остановлен. Прежние серверы сохранены.',
        'Import stopped. Existing servers retained.');
    if (_foreground) {
      _showNotice(message);
    } else {
      setState(() => _message = message);
    }
  }

  Completer<void>? _importRead;

  void _stopImportRead() {
    final read = _importRead;
    if (read != null && !read.isCompleted) read.complete();
  }

  Future<void> _importSubscriptionUrl(Uri uri) async {
    if (!_canManageSubscriptions || _writeFailed) return;
    final current = _subscriptionGuard();
    final confirmed = await showDialog<bool>(context: context,
      builder: (dialogContext) => AlertDialog(
        scrollable: true,
        title: Text(tt('Загрузить профиль?', 'Download profile?')),
        content: Text(tt('Источник: ${uri.host}\n\nЗагружайте конфигурации только '
          'от доверенного поставщика. Профиль может управлять маршрутизацией '
          'трафика. Автоматического подключения не будет.', 'Source: ${uri.host}\n\nDownload configurations only from a trusted provider. A profile can control traffic routing. It will not connect automatically.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false),
            child: Text(tt('Отмена', 'Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(dialogContext, true),
            child: Text(tt('Импортировать', 'Import'))),
        ],
      ));
    if (confirmed != true) return;
    if (!current()) return _importInterrupted();
    final stop = Completer<void>();
    setState(() => _importRead = stop);
    final SubscriptionBatch batch;
    try {
      batch = await fetchSubscriptionBatch(uri, cancelled: stop.future);
    } catch (error) {
      if (stop.isCompleted || !current()) return _importInterrupted();
      _showNotice(switch (error) {
        SubscriptionHttpException() => _subscriptionHint(error.issue),
        FormatException() => tt('Формат подписки не поддерживается или ответ слишком большой.', 'Unsupported subscription format or oversized response.'),
        _ => tt('Не удалось загрузить подписку по HTTPS. Проверьте адрес и интернет.', 'Could not load subscription over HTTPS. Check URL and internet.'),
      });
      return;
    } finally {
      if (mounted) setState(() => _importRead = null);
    }
    if (stop.isCompleted || !current()) return _importInterrupted();
    final epoch = _foregroundEpoch;
    var members = <LocalProfile>[];
    final imported = await _acceptBatch(batch, onAccepted: (items) => members = items);
    if (!imported || !_android || !_canManageSubscriptions || !_foreground ||
        epoch != _foregroundEpoch || _writeFailed) return;
    if (!_subscriptions.canAdd(uri)) {
      setState(() => _message = tt('Лимит: 32 подписки. Серверы добавлены без сохранения источника.', 'Limit: 32 subscriptions. Servers added without saving the source.'));
      return;
    }
    final canRemember = _subscriptionGuard();
    final remember = await showDialog<bool>(context: context,
      builder: (context) => AlertDialog(
        scrollable: true,
        title: Text(tt('Сохранить источник подписки?', 'Save subscription source?')),
        content: Text(tt('Ссылка будет храниться в защищённом хранилище отдельной группой. Другие подписки сохранятся. Для новой подписки автообновление выключено.',
          'The URL is kept in encrypted storage in its own group. Other subscriptions are retained. Auto-refresh is off for new subscriptions.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tt('Нет', 'No'))),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(tt('Сохранить', 'Save'))),
        ]));
    if (remember != true) return;
    if (!canRemember()) {
      if (mounted && _foreground && !_writeFailed && !_storeFailed) {
        _showNotice(tt('Серверы в библиотеке. Ссылка не сохранена. Повторите импорт, чтобы сохранить её.',
          'Servers are in your library. Import again to save the link.'));
      }
      return;
    }
    final now = widget.now().toUtc();
    final existing = _subscriptions.get(uri);
    final sources = _subscriptions.fork()..put((existing ?? SavedSubscription(uri)).attempted(now)
        .succeeded(now, usage: batch.usage), members: members);
    try {
      await _saveProfiles(staged: _profiles.fork(), stagedSources: sources);
    } catch (_) {
      _showNotice(tt('Серверы в библиотеке. Сохранить ссылку подписки не удалось.',
          'Servers are in your library. The subscription URL could not be saved.'));
    }
  }

  bool get _canRefreshSubscription => mounted && _android && _ready &&
      !_storeFailed && _foreground && _idle && !_busy && !_recovery.armed;

  void _maybeRefreshSubscription() {
    if (!_canRefreshSubscription || _writeFailed || _resumeStatusUnconfirmed) return;
    final now = widget.now().toUtc();
    final due = _subscriptions.sources.where((s) => s.due(now)).toList();
    if (due.isEmpty) return;
    // Do not change the library behind an open picker or dialog.
    if (ModalRoute.of(context)?.isCurrent != true) return;
    unawaited(_run(() => _refreshAll(due)));
  }

  Future<({int added, int skipped})?> _refreshSavedSubscription(SavedSubscription source) async {
    if (!mounted || !_subscriptions.isCurrent(source) || !_foreground || !_idle ||
        !_ready || _storeFailed || _writeFailed || _resumeStatusUnconfirmed) return null;
    final revision = _nativeStatusRevision;
    final epoch = _foregroundEpoch;
    final attempted = source.attempted(widget.now().toUtc());
    if (!await _saveSource(source, attempted)) return null;
    final save = _saveRevision;
    bool current() => _canManageSubscriptions && _foreground && _idle &&
        epoch == _foregroundEpoch &&
        !_writeFailed && !_resumeStatusUnconfirmed && revision == _nativeStatusRevision &&
        save == _saveRevision && _subscriptions.isCurrent(attempted) &&
        !_cancelRefresh;
    if (!current()) return null;
    try {
      final stop = _refreshRead = Completer<void>();
      final SubscriptionBatch batch;
      try {
        batch = await fetchSubscriptionBatch(source.uri, cancelled: stop.future);
      } finally {
        _refreshRead = null;
      }
      if (!current()) return null;
      final accepted = <LocalProfile>[];
      var skipped = batch.skipped;
      for (final profile in batch.profiles) {
        if (!current()) return null;
        try {
          checkProfileSafety(profile.config);
          await _vpn.checkConfig(profile.config).timeout(const Duration(seconds: 5));
          accepted.add(LocalProfile(profile.label, profile.config));
        } on TimeoutException {
          // A hung engine is not an authoritative partial response.
          rethrow;
        } catch (_) { skipped++; }
      }
      if (!current()) return null;
      if (accepted.isEmpty) throw StateError('No validated profiles');
      final staged = _profiles.fork();
      final added = staged.addBatch(accepted);
      final configs = accepted.map((p) => p.config).toSet();
      final sources = _subscriptions.fork()..refresh(attempted,
        attempted.succeeded(widget.now().toUtc(), usage: batch.usage),
        staged.items.where((p) => configs.contains(p.config)), complete: skipped == 0);
      try {
        if (!await _commitLibrary(staged, sources: sources, allowed: current,
            beforeWrite: () => setState(() => _refreshSaving = true))) return null;
      } catch (_) {
        _cancelRefresh = true;
        _showNotice(tt('Обновление не сохранено. Проверьте хранилище и состояние VPN.',
            'Refresh not saved. Check storage and VPN status.'));
        return null;
      }
      return (added: added, skipped: skipped);
    } on SubscriptionHttpException catch (error) {
      if (current()) setState(() {
        _refreshIssues[attempted] = error.issue;
        _message = tt('Не удалось обновить подписку. Прежние серверы сохранены.',
          'Subscription refresh failed. Existing servers retained.');
      });
      return null;
    } catch (_) {
      if (current()) setState(() => _message = tt('Не удалось обновить подписку. Прежние серверы сохранены; проверьте доступность источника и свободное место.',
        'Subscription refresh failed. Existing servers retained; check source availability and library capacity.'));
      return null;
    }
  }

  // Metadata changes never change the selected tunnel. Publish them only
  // after the full snapshot has been accepted, including the attempt time.
  Future<bool> _saveSource(SavedSubscription source, SavedSubscription? next,
      {bool retryToggle = false}) async {
    if (!_canManageSubscriptions || !_foreground || _writeFailed ||
        !_subscriptions.isCurrent(source)) return false;
    final sources = _subscriptions.fork();
    if (next == null) {
      sources.forget(source);
    } else {
      sources.replace(source, next);
    }
    try {
      await _saveProfiles(staged: _profiles.fork(), stagedSources: sources);
      return true;
    } catch (_) {
      if (!mounted) return false;
      if (_refreshProgress != null) _cancelRefresh = true;
      final message = tt('Запись не удалась. Настройки подписки не изменены.',
          'Save failed. Subscription settings are unchanged.');
      setState(() => _message = message);
      final epoch = _foregroundEpoch;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message),
        action: !retryToggle || next == null ? null : SnackBarAction(
          label: tt('Повторить', 'Retry'), onPressed: () {
            if (!mounted || _busy || epoch != _foregroundEpoch ||
                !_subscriptions.isCurrent(source)) return;
            unawaited(_run(() async {
              await _saveSource(source, next, retryToggle: true);
            }));
          })));
      return false;
    }
  }

  Future<void> _editSubscription(SavedSubscription source) async {
    if (!mounted || !_subscriptions.isCurrent(source) || _storeFailed || !_idle) return;
    final current = _subscriptionGuard();
    var title = source.title;
    var replacement = '';
    var hours = source.refreshHours;
    var auto = source.autoRefresh;
    final edited = await showModalBottomSheet<SavedSubscription>(context: context,
      isScrollControlled: true, showDragHandle: true,
      builder: (context) => StatefulBuilder(builder: (context, update) => SafeArea(
        child: Padding(padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
          child: SingleChildScrollView(padding: const EdgeInsets.all(20), child: Column(
            mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text(tt('Редактирование подписки', 'Edit subscription'),
                style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 16),
              TextFormField(initialValue: source.title, maxLength: 60,
                decoration: InputDecoration(labelText: tt('Название', 'Title'), hintText: source.uri.host),
                onChanged: (v) => title = v),
              TextFormField(obscureText: true, autocorrect: false, enableSuggestions: false,
                enableIMEPersonalizedLearning: false, keyboardType: TextInputType.visiblePassword,
                maxLength: 4096, maxLengthEnforcement: MaxLengthEnforcement.none,
                decoration: InputDecoration(labelText: tt('Новый URL (необязательно)', 'New URL (optional)'),
                  helperText: tt('Пусто — сохранить адрес', 'Blank keeps current URL')),
                onChanged: (v) => replacement = v),
              SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(tt('Автообновление', 'Auto-refresh')),
                value: auto, onChanged: (v) => update(() => auto = v)),
              DropdownButton<int>(value: hours, isExpanded: true,
                items: SavedSubscription.supportedHours.map((h) => DropdownMenuItem(
                  value: h, child: Text(tt('Каждые $h ч.', 'Every $h h')))).toList(),
                onChanged: (v) { if (v != null) update(() => hours = v); }),
              Text(tt('Только HTTPS. Замена адреса отключает автообновление, сбрасывает статистику и сохраняет старые серверы.',
                'HTTPS only. Changing the URL turns off auto-refresh, resets usage and keeps old servers.')),
              const SizedBox(height: 16),
              FilledButton(onPressed: () {
                try {
                  final uri = replacement.trim().isEmpty ? source.uri : validateSubscriptionUrl(replacement);
                  if (uri != source.uri && _subscriptions.get(uri) != null) {
                    throw const FormatException('Duplicate subscription');
                  }
                  Navigator.pop(context, source.edited(uri: uri, title: title, hours: hours, autoRefresh: auto));
                } catch (_) {
                  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tt('Проверьте название и HTTPS-адрес.', 'Check the title and HTTPS URL.'))));
                }
              }, child: Text(tt('Сохранить', 'Save'))),
            ],
          )),
        ),
      )));
    if (edited != null) await _applySubscriptionDecision(current, source, edited);
  }

  Future<void> _applySubscriptionDecision(bool Function() current, SavedSubscription source,
      SavedSubscription? edited) async {
    if (!current() || !_subscriptions.isCurrent(source) || (edited != null && !_idle)) {
      if (mounted && _foreground && !_writeFailed && !_storeFailed) {
        _showNotice(tt('Состояние изменилось. Подписка не изменена. Повторите действие.',
            'State changed. Subscription unchanged. Please try again.'));
      }
      return;
    }
    await _saveSource(source, edited);
  }

  bool _cancelRefresh = false;
  bool _refreshSaving = false;
  String? _refreshProgress;
  Completer<void>? _refreshRead;

  void _stopSubscriptionReads() {
    _stopImportRead();
    if (_refreshProgress == null || _cancelRefresh) return;
    _cancelRefresh = true;
    _refreshRead?.complete();
  }

  Future<void> _refreshAll(List<SavedSubscription> sources) async {
    _cancelRefresh = false;
    var updated = 0, partial = 0, added = 0, skipped = 0;
    try {
      for (final (index, source) in sources.indexed) {
        if (!mounted || !_foreground || !_idle || !_ready || _storeFailed ||
            _writeFailed || _cancelRefresh || _resumeStatusUnconfirmed) break;
        if (!_subscriptions.isCurrent(source)) continue;
        setState(() {
          _refreshSaving = false;
          _refreshProgress = tt('Обновление ${index + 1} из ${sources.length}',
              'Refreshing ${index + 1} of ${sources.length}');
        });
        final result = await _refreshSavedSubscription(source);
        if (!mounted) return;
        if (result == null) continue;
        updated++;
        if (result.skipped > 0) partial++;
        added += result.added;
        skipped += result.skipped;
      }
    } finally {
      if (mounted) setState(() {
        _refreshProgress = null;
        _refreshSaving = false;
        // Never replace a storage or engine error with a successful summary.
        if (_writeFailed || !_ready || (_cancelRefresh && _message.isNotEmpty)) return;
        if (_cancelRefresh && updated < sources.length) {
          _message = tt('Обновление остановлено. Сохранено $updated из ${sources.length}.',
              'Refresh stopped. Saved $updated of ${sources.length}.');
        } else if (sources.length == 1) {
          if (updated == 1) {
            _message = partial == 0
                ? tt('Обновлено. Новых серверов — $added. Старые серверы сохранены.',
                    'Refreshed. New servers: $added. Existing servers retained.')
                : tt('Обновлено частично. Новых серверов — $added, пропущено — $skipped. Прежние серверы остались в группе.',
                    'Partially refreshed. Added $added, skipped $skipped. Previous group members retained.');
          } else if (_message.isEmpty) {
            _message = tt('Обновление не завершено. Прежние серверы сохранены.',
                'Refresh incomplete. Existing servers retained.');
          }
        } else {
          _message = tt('Полностью обновлено ${updated - partial} из ${sources.length}. Частично — $partial. Без обновления — ${sources.length - updated}.',
              'Fully updated ${updated - partial} of ${sources.length}. Partial: $partial. Unchanged: ${sources.length - updated}.');
        }
      });
    }
  }

  Widget _subscriptionSourcePanel(List<SavedSubscription> sources,
      List<SavedSubscription> urgent, DateTime now) {
    final canAdd = _canManageSubscriptions && !_busy && !_writeFailed;
    if (sources.isEmpty) {
      Widget option(IconData icon, String title, String hint, VoidCallback? action) =>
        ListTile(contentPadding: EdgeInsets.zero, minLeadingWidth: 32,
          leading: Icon(icon, color: action == null ? null : ttAccent(context)),
          title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
          subtitle: Text(hint), trailing: const Icon(Icons.chevron_right),
          enabled: action != null, onTap: action);
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        _panel(Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tt('Подписки · 0', 'Subscriptions · 0'), style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          Text(tt('Выберите способ добавления. Сначала вы увидите список серверов.',
              'Choose a method. You can review servers before adding them.')),
          const SizedBox(height: 8),
          option(Icons.link, tt('По ссылке или из JSON', 'From a link or JSON'),
              tt('Вставьте адрес подписки или профиль', 'Paste a subscription link or profile'),
              canAdd ? () => _run(_importSubscription) : null),
          if (_android) option(Icons.qr_code_scanner, tt('Сканировать QR-код', 'Scan QR code'),
              tt('Открыть камеру', 'Open camera'), canAdd ? () => _run(_scanQr) : null),
          if (_trialBuild) ...[
            const Divider(),
            option(Icons.pin_outlined, tt('Код TT VPN · демо', 'TT VPN code · demo'),
                tt('Из тестового кабинета на стенде', 'From the local trial account'),
                _canPair && !_busy ? () => _run(_pairTrial) : null),
            option(Icons.offline_bolt_outlined, tt('Демосерверы без кода', 'Offline sample servers'),
                tt('Два примера без подключения и оплаты', 'Two samples without VPN or payment'),
                _canPair && !_busy ? () => _run(_tryOffline) : null),
            if (!_idle) Text(tt('Для демо отключите VPN.', 'Disconnect VPN to try the demo.')),
          ],
        ])),
        if (_message.isNotEmpty) Padding(padding: const EdgeInsets.all(12), child: Text(_message)),
      ]);
    }
    final canFilter = sources.length > 1 && urgent.isNotEmpty;
    final filtered = canFilter && _deadlinesOnly;
    final visible = filtered ? urgent : sources;
    final unfinished = visible.where(refreshUnfinished).toList();
    final canRefresh = _canRefreshSubscription && !_writeFailed && !_resumeStatusUnconfirmed;
    return _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(tt('Подписки · ${sources.length}', 'Subscriptions · ${sources.length}'),
        style: Theme.of(context).textTheme.titleLarge),
      if (canFilter) ...[
        Align(alignment: AlignmentDirectional.centerStart, child: FilterChip(
          selected: filtered,
          label: Text(tt('Проверить срок · ${urgent.length}', 'Check expiry · ${urgent.length}')),
          tooltip: tt('Срок истёк или истекает в ближайшие 72 часа', 'Expired or due within 72 hours'),
          onSelected: _busy ? null : (value) => setState(() => _deadlinesOnly = value))),
        if (filtered) Text(tt('Показаны только истёкшие подписки и те, что истекают в ближайшие 72 часа.',
            'Showing only subscriptions that expired or expire within 72 hours.')),
      ],
      const SizedBox(height: 8),
      Wrap(spacing: 8, runSpacing: 4, children: [
        FilledButton.tonalIcon(icon: const Icon(Icons.link), label: Text(tt('Добавить', 'Add')),
          onPressed: canAdd ? () => _run(_importSubscription) : null),
        if (_android) IconButton(icon: const Icon(Icons.qr_code_scanner),
          tooltip: tt('Сканировать QR-код', 'Scan QR code'),
          onPressed: canAdd ? () => _run(_scanQr) : null),
        if (_trialBuild)
          TextButton.icon(icon: const Icon(Icons.pin_outlined),
            label: Text(tt('Код TT VPN · демо', 'TT VPN code · demo')),
            onPressed: _canPair && !_busy ? () => _run(_pairTrial) : null),
        if (_refreshProgress == null)
          TextButton.icon(icon: const Icon(Icons.sync), label: Text(filtered
              ? tt('Обновить показанные', 'Refresh shown') : tt('Обновить все', 'Refresh all')),
            onPressed: canRefresh ? () => _run(() => _refreshAll(visible)) : null),
        if (_refreshProgress == null && unfinished.isNotEmpty && unfinished.length < visible.length)
          TextButton.icon(icon: const Icon(Icons.replay),
            label: Text(tt('Повторить незавершённые · ${unfinished.length}',
              'Retry unfinished · ${unfinished.length}')),
            onPressed: canRefresh ? () => _run(() => _refreshAll(unfinished)) : null),
      ]),
      if (_connected)
        Text(tt('Для обновления списка серверов отключите VPN.', 'Disconnect VPN to refresh the server list.')),
      if (_message.isNotEmpty) Text(_message),
      for (final source in visible) _subscriptionGroup(source, now),
      if (_trialBuild)
        TextButton.icon(icon: const Icon(Icons.offline_bolt_outlined),
            label: Text(tt('Демосерверы без кода', 'Offline sample servers')),
            onPressed: _canPair && !_busy ? () => _run(_tryOffline) : null),
    ]));
  }

  Widget _warning(SubscriptionWarning warning, SavedSubscription source) {
    final issue = _refreshIssues[source];
    final text = switch (warning) {
      SubscriptionWarning.expired => tt('Срок подписки истёк', 'Subscription expired'),
      SubscriptionWarning.exhausted => tt('Лимит трафика исчерпан', 'Traffic limit reached'),
      SubscriptionWarning.dueSoon => tt('До окончания подписки не более 72 часов', 'Subscription expires within 72 hours'),
      SubscriptionWarning.lowQuota => tt('Осталось не более 10% трафика', '10% of quota or less remaining'),
      SubscriptionWarning.refreshFailed => issue == null
          ? tt('Последнее обновление не завершено', 'Last refresh incomplete')
          : _subscriptionHint(issue),
    };
    final deadline = warning == SubscriptionWarning.expired || warning == SubscriptionWarning.dueSoon;
    return Semantics(liveRegion: deadline && _tab == 2 && _foreground,
      child: Padding(padding: const EdgeInsets.only(top: 5), child: Text(text,
        style: TextStyle(color: Theme.of(context).colorScheme.error, fontWeight: FontWeight.w600))));
  }

  Widget _profileSummary() {
    final all = _profiles.items;
    final favorites = all.where(_profiles.isFavorite).where((p) => p != _profiles.selected).toList();
    final shortcuts = favorites.isNotEmpty ? favorites : all.where((p) => p != _profiles.selected).toList();
    final enabled = _canManageSubscriptions && !_busy;
    final addSubscription = OutlinedButton.icon(
        icon: const Icon(Icons.add_link),
        onPressed: () => setState(() => _tab = 2),
        label: Text(tt('Добавить подписку', 'Add subscription')));
    if (all.isEmpty) {
      return _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(tt('Первое подключение', 'First connection'), style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 6),
        Text(tt('Добавьте подписку или профиль сервера. Подключение запускается кнопкой питания.',
          'Add a subscription or server profile. Tap the power button to connect.')),
        const SizedBox(height: 12),
        FilledButton.icon(icon: const Icon(Icons.content_paste),
          onPressed: enabled ? () => _run(_pasteSubscription) : null,
          label: Text(tt('Вставить из буфера', 'Paste from clipboard'))),
        Wrap(alignment: WrapAlignment.spaceEvenly, children: [
          if (_android) TextButton.icon(icon: const Icon(Icons.qr_code_scanner),
            onPressed: enabled ? () => _run(_scanQr) : null, label: const Text('QR')),
          TextButton.icon(icon: const Icon(Icons.folder_open),
            onPressed: enabled ? () => _run(_import) : null, label: Text(tt('Из файла', 'From file'))),
          TextButton(onPressed: enabled ? () => _run(_manualProfile) : null,
            child: Text(tt('Ввести вручную', 'Enter manually'))),
        ]),
        addSubscription,
      ]));
    }
    return _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (shortcuts.isNotEmpty) Text(favorites.isNotEmpty ? tt('ИЗБРАННОЕ', 'FAVORITES') :
          tt('БЫСТРЫЙ ВЫБОР', 'QUICK SELECTION'), style: const TextStyle(fontWeight: FontWeight.bold)),
      for (final item in shortcuts.take(3)) ListTile(contentPadding: EdgeInsets.zero,
        leading: Icon(_profiles.isFavorite(item) ? Icons.star_rounded : Icons.public),
        title: Text(item.label),
        onTap: enabled ? () => _selectProfileFromList(item) : null),
      OutlinedButton.icon(icon: const Icon(Icons.search),
        onPressed: enabled ? _chooseProfile : null,
        label: Text(tt('Все серверы · ${all.length}', 'All servers · ${all.length}'))),
      if (_subscriptions.sources.isEmpty) addSubscription
      else ListTile(contentPadding: EdgeInsets.zero,
        leading: const Icon(Icons.layers_outlined), trailing: const Icon(Icons.chevron_right),
        title: Text(tt('Подписки', 'Subscriptions')),
        subtitle: Text(tt('Источников · ${_subscriptions.sources.length}', 'Sources · ${_subscriptions.sources.length}')),
        onTap: () => setState(() => _tab = 2)),
    ]));
  }

  Future<void> _openTcpTests(List<LocalProfile> profiles) async {
    if (!mounted || !_ready || _busy || !_idle || !_foreground) return;
    final candidates = profiles.where((p) => !TrialPreview.isSample(p.config)).toList();
    if (candidates.isEmpty) {
      _showNotice(tt('Демосерверы исключены из проверки сети.', 'Offline samples are excluded from network tests.'));
      return;
    }
    await Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) =>
      TcpProbePage(profiles: List.unmodifiable(candidates),
        canTest: () => mounted && _ready && !_busy && _idle && _foreground)));
  }

  Widget _subscriptionGroup(SavedSubscription source, DateTime now) {
    final members = _subscriptions.members(source, _profiles);
    final usage = source.usage;
    return ExpansionTile(
      // Follow the provider when filtering. Do not put its private URL in
      // a printable value key, or transfer an expanded state by list index.
      key: ObjectKey(source.uri),
      tilePadding: EdgeInsets.zero,
      initiallyExpanded: _subscriptions.sources.length == 1,
      title: Text(source.displayTitle),
      subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('${serverCount(members.length)} · ${source.uri.host}'),
        if (usage != null) SubscriptionSummary(usage),
        for (final warning in subscriptionWarnings(source, now))
          if (warning != SubscriptionWarning.refreshFailed || !_busy) _warning(warning, source),
      ]),
      children: [
        Wrap(alignment: WrapAlignment.end, children: [
          IconButton(icon: const Icon(Icons.speed), tooltip: tt('TCP-проверка серверов', 'Server TCP test'),
            onPressed: _ready && !_busy && _idle && members.isNotEmpty ? () => _openTcpTests(members) : null),
          IconButton(icon: const Icon(Icons.refresh), tooltip: tt('Обновить', 'Refresh'),
            onPressed: _canRefreshSubscription && !_writeFailed && !_resumeStatusUnconfirmed ? () => _run(() => _refreshAll([source])) : null),
          IconButton(icon: const Icon(Icons.edit_outlined), tooltip: tt('Редактировать', 'Edit'),
            onPressed: _busy || _storeFailed || _writeFailed || !_idle ? null : () => _run(() => _editSubscription(source))),
          IconButton(icon: const Icon(Icons.qr_code), tooltip: tt('QR подписки', 'Subscription QR'),
            onPressed: _busy || _storeFailed ? null : () => _run(() => _showExportQr(source.uri.toString()))),
          IconButton(icon: const Icon(Icons.copy), tooltip: tt('Копировать ссылку', 'Copy URL'),
            onPressed: _busy || _storeFailed ? null : () => _run(() => _copyExport(source.uri.toString()))),
        ]),
        if (usage != null) ...[
          Text(tt('Трафик по данным поставщика', 'Provider-reported usage')),
          if (usage.used != null)
            Text(tt('Использовано ${formatTraffic(usage.used!)}', '${formatTraffic(usage.used!)} used')),
        ] else Text(tt('Срок и лимиты не получены.', 'Expiry and limits not received.')),
        Text(tt('Обновлено: ', 'Refreshed: ') + (source.lastSuccess?.toLocal().toString().substring(0, 16) ?? '—')),
        SwitchListTile(contentPadding: EdgeInsets.zero,
          title: Text(tt('Автообновление', 'Auto-refresh')),
          subtitle: Text(tt('Каждые ${source.refreshHours} ч. при открытии приложения с отключённым VPN.',
            'Every ${source.refreshHours} h when opening the app with VPN disconnected.')),
          value: source.autoRefresh, onChanged: _busy || _writeFailed || !_canManageSubscriptions
            ? null : (value) => _run(() async {
              await _saveSource(source, source.withAutoRefresh(value), retryToggle: true);
            })),
        if (members.isEmpty) Text(tt('Обновите подписку для определения её серверов.', 'Refresh the subscription to identify its servers.')),
        for (final item in members)
          ListTile(contentPadding: EdgeInsets.zero,
            leading: Icon(identical(_profiles.selected, item) ? Icons.check_circle : Icons.public),
            title: Text(item.label),
            subtitle: Text(_smartHistory.median(item) == null ? tt('Нет свежей проверки', 'No recent check') :
              'HTTPS: ${_smartHistory.median(item)!.inMilliseconds} ms'),
            onTap: _canManageSubscriptions && !_busy ? () => _selectProfileFromList(item) : null),
        TextButton(onPressed: _busy || _writeFailed || !_canManageSubscriptions ? null : () => _run(() async {
          final current = _subscriptionGuard();
          final confirmed = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
            scrollable: true,
            title: Text(tt('Забыть подписку?', 'Forget subscription?')),
            content: Text(tt('Ссылка и настройки подписки удалятся. Серверы останутся в библиотеке.', 'The URL and settings will be removed. Servers remain in the library.')),
            actions: [
              TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tt('Отмена', 'Cancel'))),
              FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(tt('Забыть', 'Forget'))),
            ]));
          if (confirmed == true) await _applySubscriptionDecision(current, source, null);
        }), child: Text(tt('Забыть подписку', 'Forget subscription'))),
        Text(tt('Обновление добавляет новые серверы, старые сохраняются.', 'Refresh adds new servers and retains existing ones.')),
      ]);
  }

  Future<void> _selectProfileFromList(LocalProfile item) async {
    if (!_canManageSubscriptions || !_foreground || _resumeStatusUnconfirmed ||
        _writeFailed || _busy || !_profiles.items.contains(item)) return;
    if (identical(_profiles.selected, item)) {
      _showNotice(tt('Этот сервер уже выбран.', 'This server is already selected.'));
      return;
    }
    if (_connected) {
      if (TrialPreview.isSample(item.config)) {
        _showNotice(tt('Демосервер не заменит активное подключение.', 'A demo server cannot replace an active connection.'));
        return;
      }
      final old = _profiles.selected;
      final revision = _nativeStatusRevision;
      bool current() => _canManageSubscriptions && _foreground &&
          !_resumeStatusUnconfirmed && !_writeFailed && _connected &&
          revision == _nativeStatusRevision && identical(old, _profiles.selected);
      final confirmed = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
        title: Text(tt('Сменить сервер?', 'Switch server?')),
        content: Text(tt('VPN будет временно отключён. Незащищённый трафик может идти напрямую.',
          'VPN will briefly disconnect. Unprotected traffic may go directly.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tt('Отмена', 'Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(tt('Переподключиться', 'Reconnect'))),
        ]));
      if (confirmed != true || _busy || !current()) return;
      await _run(() async {
        // Do not let the widget restart the previous profile during the handoff.
        _widgetRevision++;
        if (_android && await _widgetChannel.invokeMethod<bool>('selectProfile', null) != true) {
          throw StateError('Could not pause widget');
        }
        if (!current()) return;
        if (!await _disconnect() || !_canSwitch || !identical(old, _profiles.selected) ||
            !_profiles.items.contains(item)) {
          if (mounted) _showNotice(tt('Смена отменена. Проверьте состояние VPN.',
            'Switch cancelled. Check VPN status.'));
          return;
        }
        final stopped = _nativeStatusRevision;
        try {
          if (_android) {
            await _saveProfiles(staged: _profiles.fork()..select(item));
          } else {
            setState(() => _profiles.select(item));
          }
        } catch (_) {
          if (mounted) _showNotice(tt('Новый выбор не сохранён. Проверьте хранилище.',
            'Selection not saved. Check storage.'));
          return;
        }
        if (!_canSwitch || stopped != _nativeStatusRevision ||
            !identical(item, _profiles.selected)) return;
        await _connect(switching: true);
      });
    } else if (_idle) {
      await _run(() => _selectWhileIdle(item));
    }
  }

  Future<void> _selectWhileIdle(LocalProfile item, {bool connect = false}) async {
    if (!_canManageSubscriptions || !_idle || !_foreground || _writeFailed ||
        _resumeStatusUnconfirmed || !_profiles.items.contains(item)) return;
    final revision = _nativeStatusRevision;
    try {
      if (!await _commitLibrary(_profiles.fork()..select(item))) {
        _showNotice(tt('Смена отменена. Проверьте состояние VPN.',
            'Switch cancelled. Check VPN status.'));
        return;
      }
    } catch (_) {
      _showNotice(tt('Новый выбор не сохранён. Проверьте хранилище.',
          'Selection not saved. Check storage.'));
      return;
    }
    // The single status check in _commitLibrary is the only expected event.
    if (connect && _canSwitch && identical(item, _profiles.selected) &&
        _nativeStatusRevision == revision + (_android ? 1 : 0)) {
      await _connect();
    }
  }

  // A favorite is metadata. Never pause the selected tunnel or reset its
  // recovery policy, and never let a preference save publish a rejected star.
  bool get _canFavorite => _canManageSubscriptions && !_busy && _foreground &&
      !_writeFailed && !_resumeStatusUnconfirmed && (_connected || !_recovery.armed);

  Future<void> _toggleFavorite(LocalProfile item, {void Function(String?)? refresh}) async {
    if (!_canFavorite || !_profiles.items.contains(item)) return;
    String? error;
    await _run(() async {
      refresh?.call(null);
      final staged = _profiles.fork()..toggleFavorite(item);
      try {
        if (_android) {
          await _saveProfiles(staged: staged);
        } else {
          setState(() => _profiles.replaceFrom(staged));
        }
      } catch (_) {
        error = tt('Избранное не изменено. Повторите попытку.',
            'Favorites unchanged. Please try again.');
        if (mounted) setState(() => _message = error!);
      }
    }, metadataOnly: true);
    if (mounted) refresh?.call(error);
  }

  Widget _favoriteButton(LocalProfile item, {void Function(String?)? refresh}) {
    final active = _profiles.isFavorite(item);
    final label = active ? tt('Убрать из избранного', 'Remove favorite')
        : tt('В избранное', 'Add favorite');
    final toggle = _canFavorite ? () => _toggleFavorite(item, refresh: refresh) : null;
    return Semantics(
      container: true, excludeSemantics: true, button: true, toggled: active,
      enabled: toggle != null, label: label, onTap: toggle,
      child: IconButton(tooltip: label, onPressed: toggle,
        icon: Icon(active ? Icons.star_rounded : Icons.star_border_rounded,
          color: active ? Theme.of(context).colorScheme.primary : null)),
    );
  }

  Future<void> _chooseProfile() async {
    if (!_canManageSubscriptions || _busy) return;
    final items = _profiles.items;
    final recommended = _smartHistory.recommend(items.where((p) => !TrialPreview.isSample(p.config)).toList());
    var search = '';
    var favoritesOnly = false;
    String? favoriteError;
    var sort = ServerSort.favorites;
    String? flag;
    final flags = items.map((item) => profileCountryFlag(item.label)).whereType<String>().toSet().toList()..sort();
    await showModalBottomSheet<void>(context: context,
      showDragHandle: true, isScrollControlled: true,
      builder: (sheetContext) => StatefulBuilder(builder: (context, updateSheet) => SafeArea(child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(sheetContext).height * .82),
        child: AbsorbPointer(absorbing: _busy, child: ListView(shrinkWrap: true, padding: const EdgeInsets.all(16), children: [
          Text(tt('VPN-профили', 'VPN profiles'), style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          Text(_android ? tt('Профили сохраняются в защищённом хранилище Android.', 'Profiles are saved in encrypted Android storage.') : tt('Профили хранятся только в памяти приложения.', 'Profiles are stored in app memory only.')),
          const SizedBox(height: 8),
          if (recommended != null && _idle)
            ListTile(
              leading: const Icon(Icons.bolt),
              title: Text('Smart Connect'),
              subtitle: Text(tt('Рекомендуем: ${recommended.label} · HTTPS ${_smartHistory.median(recommended)?.inMilliseconds ?? 0} мс', 'Recommended: ${recommended.label} · HTTPS ${_smartHistory.median(recommended)?.inMilliseconds ?? 0} ms')),
              onTap: () {
                Navigator.pop(sheetContext);
                if (mounted && !_busy && _idle) {
                  unawaited(_run(() => _selectWhileIdle(recommended, connect: true)));
                }
              }),
          if (recommended == null && items.isNotEmpty)
            ListTile(leading: Icon(Icons.bolt_outlined),
              title: Text('Smart Connect'),
              subtitle: Text(tt('Подключитесь к серверам для накопления результатов проверки.', 'Connect to servers to collect test results.'))),
          TextField(
            decoration: InputDecoration(prefixIcon: const Icon(Icons.search),
              labelText: tt('Поиск по названию', 'Search by name')),
            onChanged: (value) => updateSheet(() => search = value)),
          SwitchListTile(contentPadding: EdgeInsets.zero,
            title: Text(tt('Только избранные', 'Favorites only')),
            value: favoritesOnly, onChanged: (value) => updateSheet(() => favoritesOnly = value)),
          DropdownButtonFormField<ServerSort>(
            initialValue: sort, isExpanded: true,
            decoration: InputDecoration(labelText: tt('Сортировка', 'Sort')),
            items: [
              DropdownMenuItem(value: ServerSort.favorites, child: Text(tt('Избранные сначала', 'Favorites first'))),
              DropdownMenuItem(value: ServerSort.name, child: Text(tt('По названию', 'Name'))),
              DropdownMenuItem(value: ServerSort.response, child: Text(tt('По времени HTTPS-ответа', 'HTTPS response time'))),
            ],
            onChanged: (value) { if (value != null) updateSheet(() => sort = value); }),
          if (flags.isNotEmpty) ...[
            const SizedBox(height: 8),
            Wrap(spacing: 6, runSpacing: 4, children: [
              ChoiceChip(label: Text(tt('Все страны', 'All countries')), selected: flag == null,
                onSelected: (_) => updateSheet(() => flag = null)),
              for (final country in flags)
                ChoiceChip(label: Text(country), selected: flag == country,
                  onSelected: (value) => updateSheet(() => flag = value ? country : null)),
            ]),
            Text(tt('Страны определены по флагам в названиях профилей, не по IP.', 'Countries are based on flags in profile names, not IP location.'),
              style: Theme.of(context).textTheme.bodySmall),
          ],
          if (favoriteError != null)
            Semantics(liveRegion: true, child: Text(favoriteError!,
                style: TextStyle(color: Theme.of(context).colorScheme.error))),
          if (visibleServers(_profiles, _smartHistory, search: search,
              favoritesOnly: favoritesOnly, sort: sort, flag: flag).isEmpty)
            Padding(padding: const EdgeInsets.all(12),
              child: Text(tt('Серверы не найдены', 'No servers found'))),
          for (final item in visibleServers(_profiles, _smartHistory, search: search,
              favoritesOnly: favoritesOnly, sort: sort, flag: flag))
            ListTile(
              key: ObjectKey(item),
              trailing: _favoriteButton(item, refresh: (error) {
                if (context.mounted) updateSheet(() => favoriteError = error);
              }),
              leading: Icon(identical(item, _profiles.selected) ? Icons.check_circle : Icons.public),
              title: Text(item.label),
              subtitle: Text(_smartHistory.median(item) == null ? tt('Нет свежей успешной проверки', 'No recent successful test') : tt('HTTPS: ${_smartHistory.median(item)!.inMilliseconds} мс', 'HTTPS: ${_smartHistory.median(item)!.inMilliseconds} ms')),
              onTap: () {
                Navigator.pop(sheetContext);
                if (mounted) unawaited(_selectProfileFromList(item));
              }),
          ListTile(leading: const Icon(Icons.add_circle_outline),
            title: Text(tt('Добавить профиль JSON', 'Add JSON profile')),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _canManageSubscriptions) unawaited(_run(_import));
            }),
          ListTile(leading: const Icon(Icons.content_paste),
            title: Text(tt('Вставить JSON из буфера', 'Paste JSON from clipboard')),
            subtitle: Text('sing-box / Xray Hysteria 2 / VLESS'),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _canManageSubscriptions) unawaited(_run(_pasteJson));
            }),
          ListTile(leading: const Icon(Icons.playlist_add),
            title: Text(tt('Вставить список серверов', 'Paste server list')),
            subtitle: Text('JSON, VLESS / Hysteria 2, Base64'),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _canManageSubscriptions) unawaited(_run(_pasteSubscription));
            }),
          if (_android) ListTile(leading: const Icon(Icons.qr_code_scanner),
            title: Text(tt('Сканировать QR-код', 'Scan QR code')),
            subtitle: Text(tt('Подписка или сервер', 'Subscription or server')),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _canManageSubscriptions) unawaited(_run(_scanQr));
            }),
          ListTile(leading: const Icon(Icons.link),
            title: Text(tt('Импорт по HTTPS-ссылке', 'Import from HTTPS URL')),
            subtitle: Text(tt('Подписка или JSON-профиль', 'Subscription or JSON profile')),
            onTap: () {
              Navigator.pop(sheetContext);
              if (mounted && _canManageSubscriptions) unawaited(_run(_importSubscription));
            }),
        ])),
      ))),
    );
  }

  void _clearLocalOptions() {
    _routing = null;
    _networkOptions = const NetworkOptions();
    _extraNetwork = const ExtraNetwork();
    _smartHistory.clear();
    _journal.clear();
    _routingRevision++;
    _clearProbe();
  }

  bool get _canRemove => mounted && _ready && !_busy && _idle && !_storeChanged &&
      _foreground && !_resumeStatusUnconfirmed && !_writeFailed;

  Future<void> _confirmRemoval({required bool all}) async {
    if (!_canRemove || (!all && _storeFailed)) return;
    final selected = _profiles.selected;
    if (!all && selected == null) return;
    final status = _nativeStatusRevision;
    final save = _saveRevision;
    final confirm = await showDialog<bool>(context: context,
      builder: (context) => AlertDialog(
        title: Text(all ? tt('Сбросить профили?', 'Reset profiles?') :
            tt('Удалить сервер?', 'Delete server?')),
        content: SingleChildScrollView(child: Text(all
          ? tt('Будут удалены все местные профили, избранное, ссылки подписок и сетевые настройки. Оплаченный срок сохранится.',
               'All local profiles, favorites, subscription URLs and network settings will be removed. Your paid term will not change.')
          : tt('«${selected!.label}» будет удалён из библиотеки и всех групп. При обновлении подписки сервер может вернуться.',
               '“${selected.label}” will be removed from the library and all groups. A subscription refresh can add it again.'))),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tt('Отмена', 'Cancel'))),
          TextButton(onPressed: () => Navigator.pop(context, true), child: Text(tt('Удалить', 'Delete'))),
        ]));
    if (confirm != true || !mounted) return;
    final cancelled = tt('Состояние изменилось. Удаление отменено.',
        'State changed. Deletion cancelled.');
    if (!_canRemove || status != _nativeStatusRevision || save != _saveRevision ||
        !identical(selected, _profiles.selected)) {
      _showNotice(cancelled);
      return;
    }
    await _run(() async {
      final staged = all ? ProfileLibrary() : (_profiles.fork()..removeSelected());
      final sources = all ? SubscriptionCatalog() : (_subscriptions.fork()..removeProfile(selected!));
      try {
        if (!await _commitLibrary(staged, sources: sources, reset: all)) {
          _showNotice(cancelled);
        }
      } catch (_) {
        _showNotice(tt('Удаление не выполнено. Проверьте хранилище и состояние VPN.',
            'Deletion failed. Check storage and VPN status.'));
      }
    });
  }

  Future<void> _checkInternet({bool automatic = false}) async {
    if (_busy || _probing || !_ready || !_foreground || _resumeStatusUnconfirmed ||
        !(_connected || _idle)) return;
    final check = ConnectivityProbe();
    bool current() => mounted && _foreground && identical(_activeProbe, check);
    final measured = _connected ? _profiles.selected : null;
    setState(() {
      _activeProbe = check; _probe = null; _probeMessage = '';
      _probeAge.stop(); _probeAge.reset();
    });
    try {
      final result = automatic
        ? await probeWithRetry(isCurrent: () => current() && _connected && _autoProbe,
            attempt: check.attempt, wait: check.wait)
        : await check.attempt();
      if (result != null && current()) setState(() {
        _probe = result;
        _probeAge.reset(); _probeAge.start();
        if (measured != null && _connected && identical(measured, _profiles.selected)) {
          _smartHistory.record(measured, result.responseTime);
        }
        _journal.add(DiagnosticKind.httpsPassed,
          responseMs: result.responseTime.inMilliseconds);
      });
    } catch (_) {
      if (current()) setState(() {
        if (measured != null && _connected && identical(measured, _profiles.selected)) {
          _smartHistory.record(measured, null);
        }
        _journal.add(DiagnosticKind.httpsFailed);
        _probeMessage = tt('Тестовый HTTPS-сервис недоступен. Причина пока неизвестна.', 'HTTPS test service unavailable. The cause is unknown.');
      });
    } finally {
      if (current()) {
        setState(() => _activeProbe = null);
        _maybeAutoProbe();
      }
    }
  }

  bool get _canSwitch => mounted && _foreground && _ready && !_resumeStatusUnconfirmed &&
      !_storeFailed && !_writeFailed && _status.state == VpnConnectionState.disconnected;

  void _finishPermissionWait() {
    _permissionResume?.complete();
    _permissionResume = null;
  }

  void _cancelPermissionRequest() {
    final cancel = _permissionCancel;
    if (cancel != null && !cancel.isCompleted) cancel.complete();
  }

  // Cancels the app's intent to start, never Android's system prompt.
  // A late decision belongs only to its original request. A later tap must
  // request its own permission even if the previous result is still pending.
  Future<bool?> _requestPermission() async {
    if (!_android) return _vpn.requestPermission();
    final cancel = Completer<void>();
    setState(() => _permissionCancel = cancel);
    try {
      final granted = await Future.any<bool?>([
        _vpn.requestPermission(),
        cancel.future.then<bool?>((_) => null),
      ]).timeout(const Duration(minutes: 1));
      return cancel.isCompleted ? null : granted;
    } on TimeoutException {
      if (mounted) setState(() => _message = tt(
          'Время ожидания разрешения истекло. Нажмите подключение снова.',
          'VPN permission timed out. Tap connect again.'));
      return null;
    } on PlatformException catch (error) {
      if (error.code != 'permission_in_progress') rethrow;
      if (mounted) setState(() => _message = tt(
          'Завершите предыдущий запрос разрешения Android и нажмите подключение снова.',
          'Finish the previous Android permission request, then tap connect again.'));
      return null;
    } finally {
      if (mounted) setState(() => _permissionCancel = null);
    }
  }

  Future<void> _connect({bool switching = false}) async {
    if (_profile == null || _offlineSample || _storeFailed || _writeFailed || !_foreground) return;
    final epoch = _foregroundEpoch;
    checkProfileSafety(_profile!);
    // Keep the existing event listener during a switch. Reinitializing here
    // would leave a gap between the confirmed stop and the next start.
    if (!switching) await _initialize();
    final revision = _nativeStatusRevision;
    final selected = _profiles.selected;
    bool sameRequest() => mounted && _ready && _idle && !_storeFailed && !_writeFailed &&
        revision == _nativeStatusRevision && identical(selected, _profiles.selected);
    bool current() => sameRequest() && _foreground && epoch == _foregroundEpoch &&
        !_resumeStatusUnconfirmed && (!switching || _canSwitch);
    if (!current()) return;
    final effective = await _effectiveProfile().timeout(const Duration(seconds: 5));
    if (!current() || effective == null) return;
    await _vpn.checkConfig(effective).timeout(const Duration(seconds: 5));
    if (!current()) return;
    final granted = await _requestPermission();
    if (granted == null) return;
    if (!granted) {
      if (mounted) setState(() => _message = tt('Разрешение VPN не предоставлено.', 'VPN permission was not granted.'));
      return;
    }
    if (_android && sameRequest() && epoch != _foregroundEpoch) {
      // Android can deliver the permission result before onResume. Allow a
      // brief return from the prompt, never queue a launch for a later visit.
      if (!_foreground) {
        final resumed = _permissionResume = Completer<void>();
        try {
          await resumed.future.timeout(const Duration(seconds: 2));
        } on TimeoutException {
          if (mounted) setState(() => _message = tt('Запуск отменён. Нажмите подключение снова.',
              'Start cancelled. Tap connect again.'));
          return;
        } finally {
          _permissionResume = null;
        }
      }
      if (!sameRequest() || !_foreground || _foregroundEpoch != epoch + 1) return;
      if (!await _readActionStatus() || !_canSwitch || revision + 1 != _nativeStatusRevision ||
          !identical(selected, _profiles.selected)) return;
    } else if (!current()) {
      return;
    }
    if (_android && _autoRecovery) {
      _recovery.arm();
      _recoveryProfile = _profiles.selected;
    }
    await _startAndReadStatus(effective);
  }

  Future<bool> _disconnect() async {
    _cancelRecovery();
    setState(_clearProbe);
    final revision = _nativeStatusRevision;
    final epoch = _foregroundEpoch;
    try {
      await _vpn.stop().timeout(const Duration(seconds: 12));
    } catch (_) {
      if (mounted && revision == _nativeStatusRevision) {
        setState(() => _resumeStatusUnconfirmed = true);
      }
      rethrow;
    }
    if (!mounted || !_ready || epoch != _foregroundEpoch || _lastStopConflict > revision) return false;
    return _readActionStatus();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _clearProbe();
    _stopSubscriptionReads();
    _cancelPermissionRequest();
    _finishPermissionWait();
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

  Widget _panel(Widget child) => Material(
    color: ttPanel(context),
    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20),
      side: BorderSide(color: ttOutline(context))),
    clipBehavior: Clip.antiAlias,
    child: Padding(padding: const EdgeInsets.all(16), child: child),
  );

  @override
  Widget build(BuildContext context) {
    final dark = Theme.of(context).brightness == Brightness.dark;
    final now = widget.now().toUtc();
    final sources = _storeFailed ? const <SavedSubscription>[] : _subscriptions.sources;
    final urgent = sources.where((s) => expiryWarning(s, now) != null).toList();
    final red = dark ? const Color(0xffe53935) : const Color(0xffb3261e);
    // The power indicator is native tunnel state, not the result of an HTTPS probe.
    // Probe freshness and failure are displayed separately below it.
    final color = _ready && !_resumeStatusUnconfirmed && _connected
      ? (dark ? const Color(0xff35c780) : const Color(0xff08733f))
      : !_ready || _resumeStatusUnconfirmed || _active ? (dark ? Colors.orangeAccent : const Color(0xff9a5500)) : red;
    final title = _permissionCancel != null ? tt('Ожидание разрешения VPN', 'Waiting for VPN permission') :
      !_ready || _resumeStatusUnconfirmed ? tt('Статус VPN не подтверждён', 'VPN status unconfirmed') :
      _connected ? tt('VPN подключён', 'VPN connected') :
      _status.state == VpnConnectionState.connecting ? tt('Подключение', 'Connecting') :
      _status.state == VpnConnectionState.error ? tt('Ошибка подключения', 'Connection error') :
      _idle ? tt('VPN отключён', 'VPN disconnected') : tt('Изменение состояния', 'Changing state');
    final canConnect = !_busy && _ready && !_storeFailed && !_writeFailed && !_resumeStatusUnconfirmed && _idle && _profile != null && !_offlineSample;
    final canStop = !_busy && _active;
    final action = canStop ? () => _run(() async { await _disconnect(); }) :
      canConnect ? () => _run(_connect) : null;

    return PopScope<Object?>(
      canPop: _tab == 0,
      onPopInvokedWithResult: (didPop, result) {
        if (!didPop && mounted && _tab != 0) setState(() {
          _tab = 0;
          _deadlinesOnly = false;
        });
      },
      child: Scaffold(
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
          Flexible(child: FittedBox(fit: BoxFit.scaleDown,
            child: Text(switch (_tab) {
              1 => tt('Приложения', 'Apps'),
              2 => tt('Подписки', 'Subscriptions'),
              3 => tt('Настройки', 'Settings'),
              _ => 'VPN',
            }, style: TextStyle(fontWeight: FontWeight.w800, letterSpacing: _tab == 0 ? 2 : 0)))),
        ]),
        actions: [
          if (_tab == 0) PopupMenuButton<String>(
            icon: Icon(Icons.add, size: 30, semanticLabel: tt('Действия с серверами', 'Server actions')),
            tooltip: tt('Импорт и экспорт', 'Import and export'),
            enabled: _ready && !_busy && !_storeFailed,
            onSelected: (action) {
              final selected = _profiles.selected;
              switch (action) {
                case 'subscription': if (_canManageSubscriptions) unawaited(_run(_importSubscription)); break;
                case 'paste': if (_canManageSubscriptions) unawaited(_run(_pasteSubscription)); break;
                case 'qr': if (_canManageSubscriptions) unawaited(_run(_scanQr)); break;
                case 'manual': if (_canManageSubscriptions) unawaited(_run(_manualProfile)); break;
                case 'json': if (_canManageSubscriptions) unawaited(_run(_pasteJson)); break;
                case 'file': if (_canManageSubscriptions) unawaited(_run(_import)); break;
                case 'copy': if (selected != null) unawaited(_run(() => _copyExport(selected.config))); break;
                case 'exportQr': if (selected != null) unawaited(_run(() => _showExportQr(selected.config))); break;
                case 'share': if (selected != null) unawaited(_run(() => _shareExport(selected.config))); break;
                case 'save': if (selected != null) unawaited(_run(() => _saveExport(selected.config, 'tt-vpn-server.json'))); break;
                case 'library': if (_profiles.items.isNotEmpty) unawaited(_run(() => _saveExport(encodeLibraryExport(_profiles.items), 'tt-vpn-servers.json'))); break;
              }
            },
            itemBuilder: (context) => [
              PopupMenuItem(value: 'subscription', enabled: _canManageSubscriptions, child: Text(tt('Добавить подписку', 'Add subscription'))),
              PopupMenuItem(value: 'paste', enabled: _canManageSubscriptions, child: Text(tt('Вставить из буфера обмена', 'Paste from clipboard'))),
              if (_android) PopupMenuItem(value: 'qr', enabled: _canManageSubscriptions, child: Text(tt('QR-код', 'QR code'))),
              PopupMenuItem(value: 'manual', enabled: _canManageSubscriptions, child: Text(tt('Ручной ввод', 'Manual input'))),
              PopupMenuItem(value: 'json', enabled: _canManageSubscriptions, child: Text(tt('Вставить JSON', 'Paste JSON'))),
              PopupMenuItem(value: 'file', enabled: _canManageSubscriptions, child: Text(tt('Импорт файла', 'Import file'))),
              const PopupMenuDivider(),
              PopupMenuItem(value: 'copy', enabled: _profile != null, child: Text(tt('Копировать JSON', 'Copy JSON'))),
              PopupMenuItem(value: 'exportQr', enabled: _profile != null, child: Text(tt('Показать QR сервера', 'Show server QR'))),
              if (_android) PopupMenuItem(value: 'share', enabled: _profile != null, child: Text(tt('Поделиться JSON', 'Share JSON'))),
              if (_android) PopupMenuItem(value: 'save', enabled: _profile != null, child: Text(tt('Сохранить JSON сервера', 'Save server JSON'))),
              if (_android) PopupMenuItem(value: 'library', enabled: _profiles.items.isNotEmpty, child: Text(tt('Экспорт всех серверов', 'Export all servers'))),
            ],
          ),
          Padding(padding: const EdgeInsets.only(right: 12), child: Center(child: Text('TEST', style: TextStyle(color: ttMuted(context), fontSize: 12)))),
        ],
      ),
      body: SafeArea(child: Column(children: [
        if (_storeFailed) MaterialBanner(
          content: Text(_storeChanged
            ? (_idle ? tt('Запись не подтверждена. Прочитайте сохранённые профили снова.',
                'Save not confirmed. Reload the saved profiles.')
              : tt('Отключите VPN, чтобы перечитать сохранённые профили.',
                'Disconnect VPN to reload the saved profiles.'))
            : tt('Не удалось прочитать профили. Повторите чтение без удаления данных.',
                'Could not load profiles. Retry without deleting saved data.')),
          actions: [TextButton(
            onPressed: _busy || (_storeChanged && !_idle) ? null : () => _run(() => _restoreProfiles(retry: true)),
            child: Text(tt('Прочитать снова', 'Retry loading')))])
        else if (_writeFailed) MaterialBanner(
          content: Text(tt('Изменения не сохранены. Повторите запись перед выходом.',
            'Changes not saved. Retry before leaving.')),
          actions: [TextButton(onPressed: _busy ? null : () => _run(() => _saveProfiles()),
            child: Text(tt('Повторить', 'Retry')))]),
        if (_importRead != null) ListTile(
          title: Semantics(liveRegion: true, child: Text(tt('Загрузка списка…', 'Downloading list…'))),
          trailing: TextButton(onPressed: _stopImportRead, child: Text(tt('Стоп', 'Stop')))),
        if (_refreshProgress != null) ListTile(
          title: Semantics(liveRegion: true, child: Text(_refreshSaving
              ? tt('Сохранение серверов…', 'Saving servers…')
              : _cancelRefresh ? tt('Остановка…', 'Stopping…') : _refreshProgress!)),
          trailing: _refreshSaving ? null : TextButton(
            onPressed: _cancelRefresh ? null : () => setState(_stopSubscriptionReads),
            child: Text(tt('Стоп', 'Stop')))),
        Expanded(child: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 560),
        child: IndexedStack(index: _tab, children: [
          _section([
            SizedBox(height: _compact ? 8 : 26),
            Center(child: Semantics(button: true, enabled: action != null,
              label: _active ? tt('Отключиться', 'Disconnect') : tt('Подключиться', 'Connect'),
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
            if (_permissionCancel != null) Center(child: TextButton(
              onPressed: _cancelPermissionRequest,
              child: Text(tt('Отменить запуск', 'Cancel start')))),
            if (_retryTimer != null || _checkingRetry) Center(child: TextButton(
              onPressed: () => setState(_cancelRecovery),
              child: Text(_checkingRetry
                ? tt('Проверка перед повтором · отменить', 'Checking before retry · cancel')
                : tt('Повторная попытка ${_recovery.attempts + 1}/3 · отменить', 'Retry ${_recovery.attempts + 1}/3 · cancel')))),
            const SizedBox(height: 6),
            Center(child: FittedBox(fit: BoxFit.scaleDown, child: Text(_duration,
              style: const TextStyle(fontSize: 34, fontWeight: FontWeight.w300,
                letterSpacing: 2, fontFeatures: [FontFeature.tabularFigures()])))),
            if (_connected && !_resumeStatusUnconfirmed) Text(_verified
              ? tt('HTTPS: ${_probe!.responseTime.inMilliseconds} мс · IP: ${_probe!.address}', 'HTTPS: ${_probe!.responseTime.inMilliseconds} ms · IP: ${_probe!.address}')
              : _probing ? tt('Проверка интернета (не переподключение)…', 'Checking internet (not reconnecting)…')
              : _probe != null ? tt('Последняя проверка устарела', 'Last check is stale')
               : _probeMessage.isNotEmpty ? tt('Проверка интернета не пройдена', 'Internet test failed') : tt('Трафик не проверен', 'Traffic not checked'),
              textAlign: TextAlign.center, style: TextStyle(color: ttMuted(context), fontSize: 12)),
            if (_connected && !_verified && !_resumeStatusUnconfirmed)
              Center(child: TextButton(onPressed: _probing ? _stopProbe : _busy ? null : _checkInternet,
                child: Text(_probing ? tt('Остановить проверку', 'Stop check')
                    : tt('Проверить интернет', 'Check internet')))),
            const SizedBox(height: 20),
            if (_android && _connected && _trafficSupported) ...[_trafficPanel(), const SizedBox(height: 12)],
            if (!_storeFailed && _profile != null) InkWell(borderRadius: BorderRadius.circular(20),
              onTap: _canManageSubscriptions && !_busy ? _chooseProfile : null,
              child: _panel(Row(children: [
              Container(width: 48, height: 48, decoration: BoxDecoration(
                color: dark ? const Color(0xff272a32) : const Color(0xffedf0f3), borderRadius: BorderRadius.circular(13)),
                child: _favoriteButton(_profiles.selected!)),
              const SizedBox(width: 12),
              Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(tt('СЕРВЕР', 'SERVER'), style: TextStyle(fontSize: 10, color: ttMuted(context), letterSpacing: 1)),
                Text(_profiles.selected?.label ?? tt('Выберите профиль', 'Select profile'),
                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
                if (_profile != null) Text(_offlineSample ? tt('Демо без подключения', 'Offline demo') : _protocol,
                  style: TextStyle(fontSize: 12, color: ttMuted(context))),
              ])),
              const Icon(Icons.chevron_right),
            ]))),
            const SizedBox(height: 12),
            if (!_storeFailed) _profileSummary(),
            if (_ready && _resumeStatusUnconfirmed) OutlinedButton(
              onPressed: _busy ? null : _readStatusOnResume, child: Text(tt('Уточнить статус VPN', 'Refresh VPN status'))),
            if (!_ready) OutlinedButton(onPressed: _busy ? null : () => _run(_initialize),
              child: Text(tt('Проверить движок', 'Check core'))),
            if (_message.isNotEmpty) Padding(padding: const EdgeInsets.all(8), child: Text(_message)),
          ]),
          _appsTab(),
          _section([
            if (!_storeFailed) _subscriptionSourcePanel(sources, urgent, now),
            if (const String.fromEnvironment('TT_ACCOUNT_ORIGIN') != '') ...[
              const SizedBox(height: 14), const AccountPanel(),
            ],
          ]),
          _section([
            if (_android) ...[
              _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Text(tt('Резервная копия', 'Backup'), style: Theme.of(context).textTheme.titleLarge),
                const SizedBox(height: 6),
                Text(tt('Серверы, избранное и подписки в файле с паролем. Для переноса отключите VPN.',
                    'Servers, favorites and subscriptions in a password-protected file. Disconnect VPN to transfer.')),
                Wrap(spacing: 10, children: [
                  TextButton.icon(icon: const Icon(Icons.lock_outline),
                    onPressed: _canManageSubscriptions && !_busy && _idle && !_writeFailed &&
                        (_profiles.items.isNotEmpty || _subscriptions.sources.isNotEmpty)
                      ? () => _run(() => _portableBackup(create: true)) : null,
                    label: Text(tt('Создать', 'Create'))),
                  TextButton.icon(icon: const Icon(Icons.restore),
                    onPressed: _canManageSubscriptions && !_busy && _idle && !_writeFailed
                      ? () => _run(() => _portableBackup(create: false)) : null,
                    label: Text(tt('Восстановить', 'Restore'))),
                ]),
              ])),
              const SizedBox(height: 12),
            ],
            SettingsSections(
              onLanguage: (language) {
                appLanguage.value = language;
                setState(() { _message = ''; _probeMessage = ''; });
                unawaited(_saveProfiles());
              },
              networkOptions: _android ? ListTile(
                leading: const Icon(Icons.settings_ethernet),
                title: Text('DNS · MTU · QUIC'),
                subtitle: Text(_networkOptions.isDefault ? tt('Параметры исходного профиля', 'Original profile options') : tt('Пользовательские настройки', 'Custom settings')),
                enabled: _canEditTunnel && _profile != null,
                onTap: _canEditTunnel && _profile != null ? _editNetworkOptions : null,
              ) : null,
              protection: _android ? Column(children: [
                ListTile(leading: const Icon(Icons.shield_outlined),
                  title: Text(tt('Kill Switch · системная защита', 'Kill Switch · system protection')),
                  subtitle: Text(_systemLockdown == true && _systemAlwaysOn == true
                    ? tt('Android сообщает: блокировка без VPN включена', 'Android reports: block connections without VPN enabled')
                    : _systemLockdown == false ? tt('Блокировка без VPN не включена', 'Blocking connections without VPN is disabled')
                    : tt('Состояние блокировки не подтверждено', 'Lockdown status unconfirmed')),
                  trailing: IconButton(onPressed: _refreshProtection,
                    tooltip: tt('Проверить состояние', 'Check status'), icon: const Icon(Icons.refresh))),
                Padding(padding: EdgeInsets.symmetric(horizontal: 16),
                  child: Text(tt('Поддержка постоянного VPN в TT VPN пока отключена. Системная блокировка может ограничить работу приложений вне туннеля.', 'Always-on support in TT VPN is currently disabled. System lockdown may restrict apps outside the tunnel.'))),
                TextButton(onPressed: _openSystemVpnSettings,
                  child: Text(tt('Настройки VPN Android', 'Android VPN settings'))),
              ]) : null,
              fontSize: appFontSize.value,
              onFontSize: (size) { setState(() => appFontSize.value = size); unawaited(_saveProfiles()); },
              themeMode: widget.themePreference.value,
              onTheme: (mode) { widget.themePreference.value = mode; unawaited(_saveProfiles()); },
              compact: _compact,
              onCompact: (value) { setState(() => _compact = value); unawaited(_saveProfiles()); },
              showAdvanced: _showAdvanced,
              onAdvanced: (value) { setState(() => _showAdvanced = value); unawaited(_saveProfiles()); },
              canReset: _canRemove && (_profiles.selected != null || _storeFailed ||
                  _subscriptions.sources.isNotEmpty),
              onReset: () => unawaited(_confirmRemoval(all: true)),
              coreVersion: _core,
              appVersion: _version),
            if (_android) _panel(Column(children: [
              ListTile(leading: const Icon(Icons.route),
                title: Text(tt('Proxy / Direct / Block · Inbounds', 'Proxy / Direct / Block · Inbounds')),
                subtitle: Text(tt('Домены, CIDR, SOCKS5 и HTTP', 'Domains, CIDR, SOCKS5 and HTTP')),
                onTap: _canEditTunnel && _profile != null ? _editExtraNetwork : null),
              ListTile(leading: const Icon(Icons.battery_charging_full),
                title: Text(tt('Фоновая активность', 'Background activity')),
                subtitle: Text(tt('Открыть системные настройки приложения', 'Open Android app settings')),
                onTap: () => _run(() async { await _widgetChannel.invokeMethod<bool>('openAppSettings'); })),
            ])),
            const SizedBox(height: 16),
            _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text(tt('ПРОФИЛЬ И ДВИЖОК', 'PROFILE AND CORE'), style: TextStyle(fontWeight: FontWeight.bold)),
              const SizedBox(height: 10),
              Text(tt('Профилей: ${_profiles.items.length}/${ProfileLibrary.maxProfiles}', 'Profiles: ${_profiles.items.length}/${ProfileLibrary.maxProfiles}')),
              Text(tt('Библиотека: ${formatTraffic(_profiles.estimatedStorageBytes)} / 25 МиБ (оценка)', 'Library: ${formatTraffic(_profiles.estimatedStorageBytes)} / 25 MiB (estimate)')),
              Text(tt('Добавление и выбор профилей — в разделе VPN.', 'Add and select profiles in the VPN tab.')),
              if (_profile != null) TextButton(
                onPressed: _canRemove ? () => _confirmRemoval(all: false) : null,
                child: Text(tt('Удалить выбранный профиль', 'Delete selected profile'))),
              if (_ready) OutlinedButton(onPressed: _busy ? null : () => _run(_initialize),
                child: Text(tt('Проверить движок', 'Check core'))),
              Text(tt('Не передавайте ключи в чат. Smart Connect использует свежие результаты HTTPS-проверок, а не скорость загрузки.', 'Do not share keys in chat. Smart Connect uses recent HTTPS results, not download speed.'),
                style: TextStyle(color: ttMuted(context), fontSize: 12)),
            ])),
            const SizedBox(height: 12),
            _panel(Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text(tt('ДИАГНОСТИКА СЕТИ', 'NETWORK DIAGNOSTICS'), style: TextStyle(fontWeight: FontWeight.bold)),
              ListTile(contentPadding: EdgeInsets.zero, leading: const Icon(Icons.speed),
                title: Text(tt('TCP-проверка серверов', 'Server TCP test')),
                subtitle: Text(tt('Отдельно от HTTPS-проверки VPN. Только при отключённом TT VPN.', 'Separate from the VPN HTTPS check. Only while TT VPN is disconnected.')),
                onTap: _ready && !_busy && _idle && _profiles.items.isNotEmpty ?
                  () => _openTcpTests(_profiles.items) : null),
              if (_android) SwitchListTile(contentPadding: EdgeInsets.zero,
                title: Text(tt('Повтор подключения при ошибке', 'Retry on connection error')),
                subtitle: Text(tt('До 3 попыток при ошибке запуска или смены сети. Если свернуть приложение, ожидающий повтор отменится. При обрыве трафик не блокируется.', 'Up to 3 retries on startup or network handoff errors. Leaving the app cancels a pending retry. Traffic is not blocked on failure.')),
                value: _autoRecovery,
                onChanged: _busy ? null : (value) {
                  setState(() { _autoRecovery = value; if (!value) _cancelRecovery(); });
                  unawaited(_saveProfiles());
                }),
              const SizedBox(height: 8),
              SwitchListTile(contentPadding: EdgeInsets.zero,
                title: Text(tt('Автопроверка соединения', 'Automatic connection test')),
                subtitle: Text(tt('До трёх HTTPS-проверок ipify.org при подключении и возвращении в приложение. Результат актуален 1 минуту. Можно отключить.', 'Up to three HTTPS checks against ipify.org on connection and app resume. Results are fresh for 1 minute. Can be disabled.')),
                value: _autoProbe,
                onChanged: (value) {
                  setState(() { _autoProbe = value; if (value) {
                    _autoProbeStarted = false;
                  } else {
                    _clearProbe();
                  } });
                  unawaited(_saveProfiles());
                  _maybeAutoProbe();
                }),
              Text(tt('При проверке сервис ipify.org увидит внешний IP. Профиль, ключи и данные аккаунта не отправляются.', 'The test service ipify.org sees your public IP. Profile, keys and account data are not sent.'),
                style: TextStyle(fontSize: 12, color: ttMuted(context))),
              OutlinedButton(onPressed: _probing ? _stopProbe : !_busy && _ready && !_resumeStatusUnconfirmed && (_idle || _connected)
                ? _checkInternet : null,
                child: Text(_probing ? tt('Остановить проверку', 'Stop check') : tt('Проверить интернет и IP', 'Check internet and IP'))),
              if (_probe != null) ...[
                Text(_probeFresh ? tt('HTTPS-запрос выполнен', 'HTTPS request succeeded') : tt('Последняя HTTPS-проверка устарела', 'Last HTTPS check is stale')),
                SelectableText(tt('Внешний IP: ${_probe!.address}', 'Public IP: ${_probe!.address}')),
                Text(tt('Время HTTPS-ответа: ${_probe!.responseTime.inMilliseconds} мс', 'HTTPS response time: ${_probe!.responseTime.inMilliseconds} ms')),
              ],
              if (_probeMessage.isNotEmpty) Text(_probeMessage),
              Text(tt('Тест не измеряет скорость и не доказывает, что весь трафик проходит через VPN.', 'The test does not measure speed or prove that all traffic uses the VPN.'),
                style: TextStyle(fontSize: 12, color: ttMuted(context))),
            ])),
            const SizedBox(height: 12),
            _panel(ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: Text(tt('Журнал подключения', 'Connection log')),
              subtitle: Text(tt('Событий: ${_journal.entries.length} · только текущий сеанс приложения', 'Events: ${_journal.entries.length} · current app session only')),
              children: [
                Text(tt('История содержит только состояние VPN, время событий и результат HTTPS-проверки. IP, сайты и ключи не сохраняются.', 'History contains VPN state, event times and HTTPS results only. IPs, websites and keys are not stored.')),
                if (_journal.entries.isEmpty) Padding(padding: EdgeInsets.all(12), child: Text(tt('Событий пока нет.', 'No events yet.'))),
                for (final entry in _journal.entries) ListTile(
                  dense: true,
                  title: Text(switch (entry.kind) {
                    DiagnosticKind.disconnected => tt('VPN отключён', 'VPN disconnected'),
                    DiagnosticKind.connecting => tt('Подключение', 'Connecting'),
                    DiagnosticKind.connected => tt('Туннель запущен', 'Tunnel running'),
                    DiagnosticKind.disconnecting => tt('Отключение', 'Disconnecting'),
                    DiagnosticKind.error => tt('Ошибка VPN', 'VPN error'),
                    DiagnosticKind.engineUnavailable => tt('Движок недоступен', 'Core unavailable'),
                    DiagnosticKind.httpsPassed => tt('HTTPS успешно: ${entry.responseMs} мс', 'HTTPS passed: ${entry.responseMs} ms'),
                    DiagnosticKind.httpsFailed => tt('HTTPS-проверка не пройдена', 'HTTPS test failed'),
                  }),
                  subtitle: Text('${entry.at.toLocal().toString().substring(0, 19)}')),
                TextButton(onPressed: _journal.entries.isEmpty ? null : () => setState(_journal.clear),
                  child: Text(tt('Очистить журнал', 'Clear log'))),
              ])),
            if (_message.isNotEmpty) Padding(padding: const EdgeInsets.all(8), child: Text(_message)),
          ]),
        ]),
      ))),
      ])),
      bottomNavigationBar: NavigationBar(selectedIndex: _tab,
        onDestinationSelected: (index) {
          setState(() {
            _tab = index;
            if (index != 2) _deadlinesOnly = false;
          });
          if (index == 1) unawaited(_loadRoutingApps());
        },
        destinations: [
          NavigationDestination(icon: Icon(Icons.power_settings_new), label: 'VPN'),
          NavigationDestination(icon: Icon(Icons.apps), label: tt('Приложения', 'Apps')),
          NavigationDestination(icon: Badge(
            isLabelVisible: urgent.isNotEmpty,
            label: Text('${urgent.length}', semanticsLabel: tt(
                'Истекли или истекают в течение 72 часов — ${urgent.length}',
                'Expired or due within 72 hours — ${urgent.length}')),
            child: const Icon(Icons.layers_outlined)), label: tt('Подписки', 'Subscriptions')),
          NavigationDestination(icon: Icon(Icons.tune), label: tt('Настройки', 'Settings')),
        ]),
    ));
  }

}
