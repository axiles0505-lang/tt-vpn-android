import 'dart:convert';
import 'profile.dart';
import 'profile_library.dart';
import 'clipboard_profile.dart';
import 'subscription_batch.dart';

/// Explicit, unencrypted, portable server-only export.
String encodeLibraryExport(List<LocalProfile> items) {
  if (items.isEmpty || items.length > ProfileLibrary.maxProfiles) {
    throw const FormatException('Invalid export count');
  }
  final output = jsonEncode({'format': 'tt-vpn-servers', 'version': 1,
    'items': items.map((item) => {'label': item.label, 'config': item.config}).toList()});
  if (utf8.encode(output).length > ProfileLibrary.maxLibraryBytes) {
    throw const FormatException('Export too large');
  }
  return output;
}

SubscriptionBatch? decodeLibraryExport(String raw) {
  if (!raw.trimLeft().startsWith('{')) return null;
  if (utf8.encode(raw).length > ProfileLibrary.maxLibraryBytes) {
    throw const FormatException('Import too large');
  }
  final Object? root;
  try { root = jsonDecode(raw); } on FormatException { return null; }
  if (root is! Map || root['format'] != 'tt-vpn-servers') return null;
  final items = root['items'];
  if (root['version'] != 1 || items is! List || items.isEmpty ||
      items.length > ProfileLibrary.maxProfiles) {
    throw const FormatException('Invalid server export');
  }
  final profiles = <ClipboardProfile>[];
  for (final item in items) {
    if (item is! Map || item['label'] is! String || item['config'] is! String) {
      throw const FormatException('Invalid server export entry');
    }
    profiles.add(ClipboardProfile(validateLocalProfile(item['config'] as String),
      false, label: item['label'] as String));
  }
  return SubscriptionBatch(List.unmodifiable(profiles), 0);
}
