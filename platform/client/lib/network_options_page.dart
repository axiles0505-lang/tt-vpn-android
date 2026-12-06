import 'package:flutter/material.dart';
import 'language.dart';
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
    appBar: AppBar(title: Text(tt('Сетевые параметры', 'Network options'))),
    body: ListView(padding: const EdgeInsets.all(16), children: [
      Text(tt('Настройки действуют при следующем подключении. Исходный профиль, ключи и адреса DNS-серверов не изменяются.', 'Changes apply on the next connection. The original profile, keys and DNS server addresses are unchanged.')),
      const SizedBox(height: 20),
      choice<DnsPreference>(title: tt('Стратегия DNS', 'DNS strategy'), value: dns, items: [
        DropdownMenuItem(value: DnsPreference.profile, child: Text(tt('Как в профиле', 'Use profile settings'))),
        DropdownMenuItem(value: DnsPreference.preferIpv4, child: Text(tt('Предпочитать IPv4', 'Prefer IPv4'))),
        DropdownMenuItem(value: DnsPreference.preferIpv6, child: Text(tt('Предпочитать IPv6', 'Prefer IPv6'))),
        DropdownMenuItem(value: DnsPreference.ipv4Only, child: Text(tt('Только IPv4', 'IPv4 only'))),
        DropdownMenuItem(value: DnsPreference.ipv6Only, child: Text(tt('Только IPv6', 'IPv6 only'))),
      ], onChanged: (v) { if (v != null) setState(() => dns = v); }),
      Text(tt('Стратегия DNS не отключает IPv4 или IPv6 в туннеле и не гарантирует выбор IP для всех запросов.', 'The DNS strategy does not disable IPv4 or IPv6 in the tunnel or guarantee address selection for every request.')),
      const SizedBox(height: 16),
      choice<int>(title: tt('MTU туннеля', 'Tunnel MTU'), value: mtu ?? 0, items: [
        DropdownMenuItem(value: 0, child: Text(tt('Как в профиле', 'Use profile settings'))),
        for (final n in [1280, 1360, 1400, 1500])
          DropdownMenuItem(value: n, child: Text(tt('$n байт', '$n bytes'))),
      ], onChanged: (v) => setState(() => mtu = v == 0 ? null : v)),
      const Divider(),
      SwitchListTile(contentPadding: EdgeInsets.zero,
        title: Text(tt('Доступ к локальной сети (LAN)', 'Local network access (LAN)')),
        subtitle: Text(tt('Разрешить прямые подключения к частным IP-адресам', 'Allow direct connections to private IP addresses')),
        value: allowLan, onChanged: (v) => setState(() => allowLan = v)),
      Text(tt('Используйте только в доверенной сети. Частные адреса могут находиться не только в домашней сети. Трафик к ним может идти вне VPN; правила профиля имеют приоритет. Автопоиск устройств не добавляется.', 'Use only on a trusted network. Private addresses can exist outside your home network. Traffic to them may bypass the VPN; profile rules take precedence. Device discovery is not added.')),
      const Divider(),
      Text(tt('QUIC · только Hysteria 2', 'QUIC · Hysteria 2 only'), style: TextStyle(fontWeight: FontWeight.bold)),
      const SizedBox(height: 16),
      choice<int>(title: 'Keep-alive', value: keepAlive ?? 0, items: [
        DropdownMenuItem(value: 0, child: Text(tt('Как в профиле', 'Use profile settings'))),
        for (final n in [15, 30, 60]) DropdownMenuItem(value: n, child: Text(tt('$n секунд', '$n seconds'))),
      ], onChanged: (v) => setState(() => keepAlive = v == 0 ? null : v)),
      choice<QuicPmtu>(title: tt('Определение MTU пути', 'Path MTU discovery'), value: pmtu, items: [
        DropdownMenuItem(value: QuicPmtu.profile, child: Text(tt('Как в профиле', 'Use profile settings'))),
        DropdownMenuItem(value: QuicPmtu.enabled, child: Text(tt('Включено', 'Enabled'))),
        DropdownMenuItem(value: QuicPmtu.disabled, child: Text(tt('Выключено', 'Disabled'))),
      ], onChanged: (v) { if (v != null) setState(() => pmtu = v); }),
      Text(tt('Изменяйте параметры по одному и сравнивайте стабильность. Ускорение не гарантируется. VLESS не меняется настройками QUIC.', 'Change one option at a time and compare stability. Higher speeds are not guaranteed. QUIC options do not affect VLESS.')),
      const Divider(),
      Text('TCP / Mux / XUDP · VLESS TCP', style: TextStyle(fontWeight: FontWeight.bold)),
      const SizedBox(height: 16),
      choice<int>(title: 'TCP Keep-alive', value: tcp ?? 0, items: [
        DropdownMenuItem(value: 0, child: Text(tt('Как в профиле', 'Use profile settings'))),
        for (final n in [30, 60, 120]) DropdownMenuItem(value: n, child: Text(tt('$n секунд', '$n seconds'))),
      ], onChanged: (v) => setState(() => tcp = v == 0 ? null : v)),
      choice<MuxPreference>(title: tt('Мультиплексирование', 'Multiplexing'), value: mux, items: [
        DropdownMenuItem(value: MuxPreference.profile, child: Text(tt('Как в профиле', 'Use profile settings'))),
        DropdownMenuItem(value: MuxPreference.disabled, child: Text(tt('Выключено', 'Disabled'))),
        DropdownMenuItem(value: MuxPreference.h2mux, child: Text('H2Mux')),
        DropdownMenuItem(value: MuxPreference.smux, child: Text('SMux')),
        DropdownMenuItem(value: MuxPreference.yamux, child: Text('Yamux')),
      ], onChanged: (v) { if (v != null) setState(() => mux = v); }),
      Text(tt('Включайте Mux только при подтверждённой поддержке сервером sing-box Mux. Это не Xray Mux. Для Vision включение Mux недоступно.', 'Enable Mux only when the server supports sing-box Mux. This is not Xray Mux. Mux cannot be enabled with Vision.')),
      const SizedBox(height: 16),
      choice<UdpEncoding>(title: tt('Кодирование UDP', 'UDP encoding'), value: udp, items: [
        DropdownMenuItem(value: UdpEncoding.profile, child: Text(tt('Как в профиле', 'Use profile settings'))),
        DropdownMenuItem(value: UdpEncoding.xudp, child: Text('XUDP')),
        DropdownMenuItem(value: UdpEncoding.plain, child: Text(tt('Обычный UDP VLESS', 'Standard VLESS UDP'))),
      ], onChanged: (v) { if (v != null) setState(() => udp = v); }),
      Text(tt('При активном sing-box Mux выбор UDP-кодирования не применяется. Vision требует совместимого UDP-режима. Hysteria 2 эти параметры не изменяют.', 'UDP encoding does not apply when sing-box Mux is active. Vision requires compatible UDP encoding. Hysteria 2 is unaffected.')),
      const Divider(),
      Text('TLS / uTLS · VLESS TCP', style: TextStyle(fontWeight: FontWeight.bold)),
      const SizedBox(height: 16),
      choice<TlsFingerprint>(title: 'uTLS fingerprint', value: fingerprint, items: [
        DropdownMenuItem(value: TlsFingerprint.profile, child: Text(tt('Как в профиле', 'Use profile settings'))),
        DropdownMenuItem(value: TlsFingerprint.chrome, child: Text('Chrome')),
        DropdownMenuItem(value: TlsFingerprint.firefox, child: Text('Firefox')),
        DropdownMenuItem(value: TlsFingerprint.edge, child: Text('Edge')),
        DropdownMenuItem(value: TlsFingerprint.safari, child: Text('Safari')),
        DropdownMenuItem(value: TlsFingerprint.ios, child: Text('iOS')),
      ], onChanged: (v) { if (v != null) setState(() => fingerprint = v); }),
      Text(tt('Изменяется только уже включённый uTLS. Проверка TLS и параметры REALITY сохраняются.', 'Only existing enabled uTLS is changed. TLS verification and REALITY settings are preserved.')),
      const SizedBox(height: 16),
      choice<TlsFragmentation>(title: tt('Фрагментация TLS', 'TLS fragmentation'), value: fragmentation, items: [
        DropdownMenuItem(value: TlsFragmentation.profile, child: Text(tt('Как в профиле', 'Use profile settings'))),
        DropdownMenuItem(value: TlsFragmentation.disabled, child: Text(tt('Выключена', 'Disabled'))),
        DropdownMenuItem(value: TlsFragmentation.tcp, child: Text('TCP')),
        DropdownMenuItem(value: TlsFragmentation.record, child: Text('TLS record')),
      ], onChanged: (v) { if (v != null) setState(() => fragmentation = v); }),
      Text(tt('Фрагментация применяется только к обычному TLS поверх TCP. Для REALITY и Hysteria 2 эта настройка не применяется. Параметры шумов Xray не поддерживаются.', 'Fragmentation applies only to ordinary TLS over TCP. It does not apply to REALITY or Hysteria 2. Xray noise options are unsupported.')),
      const SizedBox(height: 16),
      OutlinedButton(onPressed: () => setState(() {
        dns = DnsPreference.profile; mtu = null; keepAlive = null; pmtu = QuicPmtu.profile; allowLan = false;
        mux = MuxPreference.profile; udp = UdpEncoding.profile; tcp = null;
        fingerprint = TlsFingerprint.profile; fragmentation = TlsFragmentation.profile;
      }), child: Text(tt('Восстановить исходные параметры', 'Restore profile defaults'))),
      FilledButton(onPressed: () => Navigator.pop(context, NetworkOptions(
        dns: dns, mtu: mtu, quicKeepAlive: keepAlive, quicPmtu: pmtu, allowLan: allowLan,
        mux: mux, udpEncoding: udp, tcpKeepAlive: tcp,
        fingerprint: fingerprint, tlsFragmentation: fragmentation)),
        child: Text(tt('Проверить и сохранить', 'Validate and save'))),
    ]),
  );
}
