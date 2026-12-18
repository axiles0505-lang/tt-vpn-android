import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/portable_backup.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/saved_subscription.dart';
import 'package:tt_vpn/subscription_catalog.dart';
import 'package:tt_vpn/subscription_batch.dart';

void main() {
  String profile(int n) =>
      parseSubscriptionBatch('hy2://test@demo$n.example:443')
          .profiles
          .single
          .config;
  final url = Uri.parse('https://unit.example/profile');
  final source = SavedSubscription(url, autoRefresh: true, title: 'Пробный');
  test('wipe writable data without aborting on an immutable channel reply', () {
    final buffer = Uint8List.fromList([7, 8, 9]);
    final readOnly = buffer.asUnmodifiableView();
    expect(() => readOnly.fillRange(0, readOnly.length, 0), throwsUnsupportedError);
    clearBackupBytes(readOnly);
    expect(buffer, [7, 8, 9]);
    clearBackupBytes(buffer);
    expect(buffer, [0, 0, 0]);
  });
  test(
      'round trip preserves selection, groups and favorites with refresh disabled',
      () {
    final library = ProfileLibrary();
    final a = library.add('A', profile(1));
    final b = library.add('B', profile(2));
    library.toggleFavorite(b);
    library.select(a);
    final catalog = SubscriptionCatalog()..put(source, members: [a, b]);
    final result = stageBackup(backupPayload(library, catalog),
        ProfileLibrary(), SubscriptionCatalog());
    expect(result.library.selected!.label, 'A');
    expect(result.library.isFavorite(result.library.items.last), isTrue);
    expect(result.sources.sources.single.autoRefresh, isFalse);
    expect(
        result.sources.members(result.sources.sources.single, result.library),
        result.library.items);
    expect(result.addedProfiles, 2);
    expect(result.addedSources, 1);
    expect(catalog.get(url)!.autoRefresh, isTrue);
  });
  test(
      'merge cannot replace local settings or current profile, repeats are idempotent',
      () {
    final old = ProfileLibrary();
    final a = old.add('Local A', profile(1));
    final mine = SubscriptionCatalog()..put(source, members: [a]);
    final other = ProfileLibrary();
    final b = other.add('B', profile(2));
    other.add('Remote A', profile(1));
    final theirs = SubscriptionCatalog()
      ..put(source.withAutoRefresh(false), members: [b]);
    final data = backupPayload(other, theirs);
    final result = stageBackup(data, old, mine);
    expect(result.library.selected, same(a));
    expect(result.sources.get(url)!.autoRefresh, isTrue);
    expect(result.sources.members(source, result.library), [a]);
    expect(result.addedSources, 0);
    expect(result.addedProfiles, 1);
    expect(old.items, [a]);
    expect(stageBackup(data, result.library, result.sources).addedProfiles, 0);
  });
  test('invalid reference or unsafe profile leaves the live library untouched',
      () {
    final lib = ProfileLibrary();
    final a = lib.add('Local A', profile(1));
    final sources = SubscriptionCatalog()..put(source, members: [a]);
    final data = jsonDecode(utf8.decode(backupPayload(lib, sources)));
    data['sources'][0]['members'] = [7];
    expect(() => stageBackup(utf8.encode(jsonEncode(data)), lib, sources),
        throwsFormatException);
    data['sources'][0]['members'] = [0];
    final config = jsonDecode(a.config);
    config['log'] = {'output': 'private.log'};
    data['library']['items'][0]['config'] = jsonEncode(config);
    expect(() => stageBackup(utf8.encode(jsonEncode(data)), lib, sources),
        throwsFormatException);
    expect(lib.items, [a]);
    expect(sources.members(source, lib), [a]);
  });
}
