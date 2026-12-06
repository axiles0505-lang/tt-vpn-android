import 'package:flutter/material.dart';
import 'language.dart';
import 'profile_library.dart';
import 'tcp_probe.dart';

class TcpProbePage extends StatefulWidget {
  final List<LocalProfile> profiles;
  final bool Function() canTest;
  const TcpProbePage({super.key, required this.profiles, required this.canTest});
  @override
  State<TcpProbePage> createState() => _TcpProbePageState();
}

class _TcpProbePageState extends State<TcpProbePage> with WidgetsBindingObserver {
  int timeout = 5;
  int generation = 0;
  bool running = false;
  final results = <LocalProfile, Duration?>{};
  LocalProfile? active;
  bool byLatency = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }
  @override
  void dispose() {
    generation++;
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed && running) stop();
  }

  void stop() {
    if (!mounted) return;
    generation++;
    setState(() { running = false; active = null; });
  }

  Future<void> run(List<LocalProfile> profiles) async {
    if (running || !widget.canTest()) return;
    final id = ++generation;
    final duration = Duration(seconds: timeout);
    setState(() => running = true);
    try {
      for (final profile in profiles) {
        if (!mounted || generation != id || !widget.canTest()) break;
        final target = tcpTarget(profile);
        if (target == null) continue;
        setState(() { active = profile; results.remove(profile); });
        final measured = await tcpProbe(target, duration);
        if (!mounted || generation != id || !widget.canTest()) break;
        setState(() => results[profile] = measured);
      }
    } finally {
      if (mounted && generation == id) setState(() { running = false; active = null; });
    }
  }

  @override
  Widget build(BuildContext context) {
    final items = widget.profiles.toList();
    if (byLatency) {
      items.sort((a, b) => (results[a]?.inMicroseconds ?? 0x7fffffffffffffff)
        .compareTo(results[b]?.inMicroseconds ?? 0x7fffffffffffffff));
    }
    final eligible = items.where((p) => tcpTarget(p) != null).toList();
    return Scaffold(
      appBar: AppBar(title: Text(tt('TCP-проверка серверов', 'Server TCP test'))),
      body: SafeArea(child: Column(children: [
        Padding(padding: const EdgeInsets.all(16), child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(tt('Проверяет установление TCP-соединения с адресом сервера через текущую сеть Android. Не измеряет скорость и не проверяет VPN-аутентификацию. UDP-профили не тестируются.',
            'Checks TCP connection setup to the server through the current Android network. Not a speed or VPN authentication test. UDP profiles are not tested.')),
          Text(tt('Тайм-аут: $timeout сек.', 'Timeout: $timeout s')),
          Slider(value: timeout.toDouble(), min: 5, max: 15, divisions: 10,
            label: '$timeout', onChanged: running ? null : (v) => setState(() => timeout = v.round())),
          SwitchListTile(contentPadding: EdgeInsets.zero,
            title: Text(tt('Сортировать по результату', 'Sort by result')),
            value: byLatency, onChanged: (v) => setState(() => byLatency = v)),
          FilledButton(onPressed: running ? stop : eligible.isEmpty ? null : () => run(eligible),
            child: Text(running ? tt('Остановить', 'Stop') : tt('Проверить все (${eligible.length})', 'Test all (${eligible.length})'))),
        ])),
        Expanded(child: ListView.builder(itemCount: items.length, itemBuilder: (context, index) {
          final item = items[index];
          final supported = tcpTarget(item) != null;
          final value = results[item];
          final tested = results.containsKey(item);
          return ListTile(
            title: Text(item.label, maxLines: 2, overflow: TextOverflow.ellipsis),
            subtitle: Text(!supported ? tt('TCP-тест не поддерживается', 'TCP test unsupported') :
              identical(active, item) ? tt('Проверяем…', 'Testing…') :
              !tested ? tt('Не проверен', 'Not tested') :
              value == null ? tt('TCP не ответил', 'TCP unavailable') : '${value.inMilliseconds} ms'),
            trailing: IconButton(icon: const Icon(Icons.speed),
              tooltip: tt('Проверить сервер', 'Test server'),
              onPressed: running || !supported ? null : () => run([item])),
          );
        })),
      ])),
    );
  }
}
