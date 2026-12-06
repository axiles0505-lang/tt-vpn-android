import 'package:flutter/material.dart';
import 'network_options.dart';

class NetworkOptionsPage extends StatefulWidget {
  final NetworkOptions initial;
  const NetworkOptionsPage({super.key, required this.initial});
  @override
  State<NetworkOptionsPage> createState() => _NetworkOptionsPageState();
}

class _NetworkOptionsPageState extends State<NetworkOptionsPage> {
  late DnsPreference dns = widget.initial.dns;
  late int? mtu = widget.initial.mtu;
  late int? keepAlive = widget.initial.quicKeepAlive;
  late QuicPmtu pmtu = widget.initial.quicPmtu;
  late bool allowLan = widget.initial.allowLan;
  late MuxPreference mux = widget.initial.mux;
  late UdpEncoding udp = widget.initial.udpEncoding;
  late int? tcp = widget.initial.tcpKeepAlive;
  late TlsFingerprint fingerprint = widget.initial.fingerprint;
  late TlsFragmentation fragmentation = widget.initial.tlsFragmentation;

  Widget choice<T>({required String title, required T value,
    required List<DropdownMenuItem<T>> items, required ValueChanged<T?> onChanged}) =>
      Padding(padding: const EdgeInsets.only(bottom: 16),
        child: DropdownButtonFormField<T>(
          key: ValueKey((title, value)), initialValue: value, isExpanded: true,
          decoration: InputDecoration(labelText: title, border: const OutlineInputBorder()),
          items: items, onChanged: onChanged,
        ));

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Сетевые параметры')),
    body: ListView(padding: const EdgeInsets.all(16), children: [
      const Text('Настройки действуют при следующем подключении. Исходный профиль, ключи и адреса DNS-серверов не изменяются.'),
      const SizedBox(height: 20),
      choice<DnsPreference>(title: 'Стратегия DNS', value: dns, items: const [
        DropdownMenuItem(value: DnsPreference.profile, child: Text('Как в профиле')),
        DropdownMenuItem(value: DnsPreference.preferIpv4, child: Text('Предпочитать IPv4')),
        DropdownMenuItem(value: DnsPreference.preferIpv6, child: Text('Предпочитать IPv6')),
        DropdownMenuItem(value: DnsPreference.ipv4Only, child: Text('Только IPv4')),
        DropdownMenuItem(value: DnsPreference.ipv6Only, child: Text('Только IPv6')),
      ], onChanged: (v) { if (v != null) setState(() => dns = v); }),
      const Text('Стратегия DNS не отключает IPv4 или IPv6 в туннеле и не гарантирует выбор IP для всех запросов.'),
      const SizedBox(height: 16),
      choice<int>(title: 'MTU туннеля', value: mtu ?? 0, items: [
        const DropdownMenuItem(value: 0, child: Text('Как в профиле')),
        for (final n in [1280, 1360, 1400, 1500])
          DropdownMenuItem(value: n, child: Text('$n байт')),
      ], onChanged: (v) => setState(() => mtu = v == 0 ? null : v)),
      const Divider(),
      SwitchListTile(contentPadding: EdgeInsets.zero,
        title: const Text('Доступ к локальной сети (LAN)'),
        subtitle: const Text('Разрешить прямые подключения к частным IP-адресам'),
        value: allowLan, onChanged: (v) => setState(() => allowLan = v)),
      const Text('Используйте только в доверенной сети. Частные адреса могут находиться не только в домашней сети. Трафик к ним может идти вне VPN; правила профиля имеют приоритет. Автопоиск устройств не добавляется.'),
      const Divider(),
      const Text('QUIC · только Hysteria 2', style: TextStyle(fontWeight: FontWeight.bold)),
      const SizedBox(height: 16),
      choice<int>(title: 'Keep-alive', value: keepAlive ?? 0, items: [
        const DropdownMenuItem(value: 0, child: Text('Как в профиле')),
        for (final n in [15, 30, 60]) DropdownMenuItem(value: n, child: Text('$n секунд')),
      ], onChanged: (v) => setState(() => keepAlive = v == 0 ? null : v)),
      choice<QuicPmtu>(title: 'Определение MTU пути', value: pmtu, items: const [
        DropdownMenuItem(value: QuicPmtu.profile, child: Text('Как в профиле')),
        DropdownMenuItem(value: QuicPmtu.enabled, child: Text('Включено')),
        DropdownMenuItem(value: QuicPmtu.disabled, child: Text('Выключено')),
      ], onChanged: (v) { if (v != null) setState(() => pmtu = v); }),
      const Text('Изменяйте параметры по одному и сравнивайте стабильность. Ускорение не гарантируется. VLESS не меняется настройками QUIC.'),
      const Divider(),
      const Text('TCP / Mux / XUDP · VLESS TCP', style: TextStyle(fontWeight: FontWeight.bold)),
      const SizedBox(height: 16),
      choice<int>(title: 'TCP Keep-alive', value: tcp ?? 0, items: [
        const DropdownMenuItem(value: 0, child: Text('Как в профиле')),
        for (final n in [30, 60, 120]) DropdownMenuItem(value: n, child: Text('$n секунд')),
      ], onChanged: (v) => setState(() => tcp = v == 0 ? null : v)),
      choice<MuxPreference>(title: 'Мультиплексирование', value: mux, items: const [
        DropdownMenuItem(value: MuxPreference.profile, child: Text('Как в профиле')),
        DropdownMenuItem(value: MuxPreference.disabled, child: Text('Выключено')),
        DropdownMenuItem(value: MuxPreference.h2mux, child: Text('H2Mux')),
        DropdownMenuItem(value: MuxPreference.smux, child: Text('SMux')),
        DropdownMenuItem(value: MuxPreference.yamux, child: Text('Yamux')),
      ], onChanged: (v) { if (v != null) setState(() => mux = v); }),
      const Text('Включайте Mux только при подтверждённой поддержке сервером sing-box Mux. Это не Xray Mux. Для Vision включение Mux недоступно.'),
      const SizedBox(height: 16),
      choice<UdpEncoding>(title: 'Кодирование UDP', value: udp, items: const [
        DropdownMenuItem(value: UdpEncoding.profile, child: Text('Как в профиле')),
        DropdownMenuItem(value: UdpEncoding.xudp, child: Text('XUDP')),
        DropdownMenuItem(value: UdpEncoding.plain, child: Text('Обычный UDP VLESS')),
      ], onChanged: (v) { if (v != null) setState(() => udp = v); }),
      const Text('При активном sing-box Mux выбор UDP-кодирования не применяется. Vision требует совместимого UDP-режима. Hysteria 2 эти параметры не изменяют.'),
      const Divider(),
      const Text('TLS / uTLS · VLESS TCP', style: TextStyle(fontWeight: FontWeight.bold)),
      const SizedBox(height: 16),
      choice<TlsFingerprint>(title: 'uTLS fingerprint', value: fingerprint, items: const [
        DropdownMenuItem(value: TlsFingerprint.profile, child: Text('Как в профиле')),
        DropdownMenuItem(value: TlsFingerprint.chrome, child: Text('Chrome')),
        DropdownMenuItem(value: TlsFingerprint.firefox, child: Text('Firefox')),
        DropdownMenuItem(value: TlsFingerprint.edge, child: Text('Edge')),
        DropdownMenuItem(value: TlsFingerprint.safari, child: Text('Safari')),
        DropdownMenuItem(value: TlsFingerprint.ios, child: Text('iOS')),
      ], onChanged: (v) { if (v != null) setState(() => fingerprint = v); }),
      const Text('Изменяется только уже включённый uTLS. Проверка TLS и параметры REALITY сохраняются.'),
      const SizedBox(height: 16),
      choice<TlsFragmentation>(title: 'Фрагментация TLS', value: fragmentation, items: const [
        DropdownMenuItem(value: TlsFragmentation.profile, child: Text('Как в профиле')),
        DropdownMenuItem(value: TlsFragmentation.disabled, child: Text('Выключена')),
        DropdownMenuItem(value: TlsFragmentation.tcp, child: Text('TCP')),
        DropdownMenuItem(value: TlsFragmentation.record, child: Text('TLS record')),
      ], onChanged: (v) { if (v != null) setState(() => fragmentation = v); }),
      const Text('Фрагментация применяется только к обычному TLS поверх TCP. Для REALITY и Hysteria 2 эта настройка не применяется. Параметры шумов Xray не поддерживаются.'),
      const SizedBox(height: 16),
      OutlinedButton(onPressed: () => setState(() {
        dns = DnsPreference.profile; mtu = null; keepAlive = null; pmtu = QuicPmtu.profile; allowLan = false;
        mux = MuxPreference.profile; udp = UdpEncoding.profile; tcp = null;
        fingerprint = TlsFingerprint.profile; fragmentation = TlsFragmentation.profile;
      }), child: const Text('Восстановить исходные параметры')),
      FilledButton(onPressed: () => Navigator.pop(context, NetworkOptions(
        dns: dns, mtu: mtu, quicKeepAlive: keepAlive, quicPmtu: pmtu, allowLan: allowLan,
        mux: mux, udpEncoding: udp, tcpKeepAlive: tcp,
        fingerprint: fingerprint, tlsFragmentation: fragmentation)),
        child: const Text('Проверить и сохранить')),
    ]),
  );
}
