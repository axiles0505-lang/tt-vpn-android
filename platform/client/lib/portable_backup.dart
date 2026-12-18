import 'dart:convert';
import 'dart:typed_data';

import 'profile_library.dart';
import 'profile_safety.dart';
import 'subscription_catalog.dart';

const backupLimit = 27 * 1024 * 1024;
const backupOverhead = 52;

bool looksLikeBackup(Uint8List data) =>
    data.length > backupOverhead &&
    data.length <= backupLimit + backupOverhead &&
    String.fromCharCodes(data.take(8)) == 'TTVPN01\n';

/// Wipe app-owned bytes. Flutter may expose a read-only view over the
/// platform reply. Release that view without creating another plaintext copy.
void clearBackupBytes(Uint8List bytes) {
  try {
    bytes.fillRange(0, bytes.length, 0);
  } on UnsupportedError {
    // The engine owns this immutable buffer. Android wipes its writable
    // output immediately after serializing the method-channel response.
  }
}

/// Only portable data is included. No account session, app routing, local
/// listener credentials or permissions are carried to a different device.
Uint8List backupPayload(ProfileLibrary library, SubscriptionCatalog sources) {
  final bytes = utf8.encode(jsonEncode({
    'format': 'tt-vpn-private',
    'version': 1,
    'library': library.snapshot(),
    'sources': sources.snapshot(library),
  }));
  if (bytes.length > backupLimit)
    throw const FormatException('Backup too large');
  return bytes;
}

class BackupMerge {
  final ProfileLibrary library;
  final SubscriptionCatalog sources;
  final int addedProfiles;
  final int addedSources;
  final int addedFavorites;
  final List<LocalProfile> imported;
  int get existingProfiles => imported.length - addedProfiles;
  bool get hasChanges =>
      addedProfiles > 0 || addedSources > 0 || addedFavorites > 0;
  const BackupMerge(this.library, this.sources, this.addedProfiles,
      this.addedSources, this.addedFavorites, this.imported);
}

/// Called only after authenticated decryption. Keep local selection and local
/// subscription settings. Incoming URLs do not trigger any network requests.
BackupMerge stageBackup(
    Uint8List bytes, ProfileLibrary current, SubscriptionCatalog sources) {
  if (bytes.length > backupLimit)
    throw const FormatException('Backup too large');
  final data = jsonDecode(utf8.decode(bytes));
  if (data is! Map ||
      data['format'] != 'tt-vpn-private' ||
      data['version'] != 1) {
    throw const FormatException('Unsupported backup');
  }
  final incoming = ProfileLibrary()..restore(data['library']);
  final remote = SubscriptionCatalog()..restore(data['sources'], incoming);
  final staged = current.fork();
  final catalog = SubscriptionCatalog()
    ..restore(sources.snapshot(current), staged);
  var addedFavorites = 0;
  final mapping = <LocalProfile, LocalProfile>{};
  for (final item in incoming.items) {
    checkProfileSafety(item.config);
    final local = staged.add(item.label, item.config);
    mapping[item] = local;
    if (incoming.isFavorite(item) && !staged.isFavorite(local)) {
      staged.toggleFavorite(local);
      addedFavorites++;
    }
  }
  final selection = current.selected ?? mapping[incoming.selected];
  if (selection != null) staged.select(selection);
  for (final provider in remote.sources) {
    // Do not change membership, metadata or refresh preferences of existing sources.
    if (catalog.get(provider.uri) != null) continue;
    catalog.put(provider.withAutoRefresh(false),
        members:
            remote.members(provider, incoming).map((item) => mapping[item]!));
  }
  return BackupMerge(
      staged,
      catalog,
      staged.items.length - current.items.length,
      catalog.sources.length - sources.sources.length,
      addedFavorites,
      incoming.items);
}
