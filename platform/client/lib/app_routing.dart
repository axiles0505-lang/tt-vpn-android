import 'dart:convert';

const recommendedPackages = {
  'com.google.android.youtube',
  'com.instagram.android',
  'com.facebook.katana',
  'com.facebook.orca',
  'org.telegram.messenger',
  'org.telegram.messenger.web',
  'com.whatsapp',
  'com.whatsapp.w4b',
  'com.openai.chatgpt',
  'com.twitter.android',
  'com.discord',
};

enum AppRoutingMode { all, selected, except }

/// Applies Android per-app TUN selection to an ephemeral copy of the profile.
/// Never use an empty allowlist: Android treats it as an unrestricted VPN.
String withAppRouting(String profile, AppRoutingMode mode,
    Set<String> selected, Set<String> installed,
    {required String ownPackage}) {
  final data = jsonDecode(profile) as Map<String, dynamic>;
  final inbounds = data['inbounds'] as List;
  final tunnels = inbounds.whereType<Map>().where((x) => x['type'] == 'tun').toList();
  if (tunnels.length != 1) {
    throw const FormatException('Exactly one TUN inbound required');
  }
  final tun = tunnels.single;
  tun.remove('include_package');
  tun.remove('exclude_package');
  final effective = selected.intersection(installed)..remove(ownPackage);
  if (mode == AppRoutingMode.selected) {
    if (effective.isEmpty) throw StateError('Select at least one installed app');
    // Keep TT VPN itself inside the tunnel so explicit HTTPS diagnostics
    // use the VPN. The control socket is protected by the native engine.
    tun['include_package'] = [...effective, ownPackage]..sort();
  } else if (mode == AppRoutingMode.except && effective.isNotEmpty) {
    tun['exclude_package'] = effective.toList()..sort();
  }
  return jsonEncode(data);
}
