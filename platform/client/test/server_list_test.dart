import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/server_list.dart';
import 'package:tt_vpn/smart_connect.dart';

String fixture(String tag) => '{"inbounds":[{"type":"tun"}],"outbounds":[{"type":"vless","tag":"$tag"}]}';

void main() {
  test('favorites survive batch import, restore and selection', () {
    final library = ProfileLibrary();
    final a = library.add('🇳🇱 Netherlands', fixture('a'));
    library.toggleFavorite(a);
    library.addBatch([LocalProfile('🇩🇪 Germany', fixture('b'))]);
    expect(library.selected!.label, a.label);
    expect(library.isFavorite(library.selected!), true);
    final restored = ProfileLibrary()..restore(library.snapshot());
    expect(restored.isFavorite(restored.selected!), true);
    restored.removeSelected();
    expect(restored.isFavorite(restored.selected!), false);
  });
  test('filter by name, provider flag and favorites without changing selection', () {
    final library = ProfileLibrary();
    final history = SmartConnectHistory();
    final a = library.add('🇳🇱 Netherlands', fixture('a'));
    final b = library.add('🇩🇪 Germany', fixture('b'));
    final c = library.add('Other', fixture('c'));
    library.toggleFavorite(a);
    expect(visibleServers(library, history), [a,b,c]);
    expect(visibleServers(library, history, favoritesOnly: true), [a]);
    expect(visibleServers(library, history, search: ' GERMANY '), [b]);
    expect(visibleServers(library, history, flag: '🇩🇪'), [b]);
    expect(profileCountryFlag(c.label), isNull);
    expect(library.selected, c);
  });
  test('response ordering uses fresh successful measurements only', () {
    final library = ProfileLibrary();
    final history = SmartConnectHistory();
    final a = library.add('A', fixture('a'));
    final b = library.add('B', fixture('b'));
    final c = library.add('C', fixture('c'));
    final now = DateTime.utc(2026,12,6);
    history.record(a, const Duration(milliseconds: 100), now: now.subtract(const Duration(minutes: 16)));
    history.record(b, const Duration(milliseconds: 200), now: now);
    history.record(c, const Duration(milliseconds: 80), now: now);
    expect(visibleServers(library, history, sort: ServerSort.response, now: now), [c,b,a]);
    history.record(c, null, now: now);
    expect(visibleServers(library, history, sort: ServerSort.response, now: now), [b,a,c]);
  });
}
