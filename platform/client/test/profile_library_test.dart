import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/profile_library.dart';

String fixture(String tag) => '{"inbounds":[{"type":"tun"}],"outbounds":[{"type":"vless","tag":"$tag"}]}';

void main() {
  test('snapshot restores names and selected profile', () {
    final library = ProfileLibrary();
    final a = library.add('🇳🇱 Netherlands', fixture('a'));
    library.add('B', fixture('b'));
    library.select(a);
    final restored = ProfileLibrary()..restore(library.snapshot());
    expect(restored.selected!.label, a.label);
    expect(restored.selected!.config, a.config);
    expect(restored.items.length, 2);
  });
  test('invalid snapshot does not replace existing profiles', () {
    final library = ProfileLibrary();
    final a = library.add('A', fixture('a'));
    final invalid = library.snapshot()..['selected'] = 99;
    expect(() => library.restore(invalid), throwsFormatException);
    expect(library.selected, a);
  });
  test('select multiple local profiles and remove selected', () {
    final library = ProfileLibrary();
    final a = library.add('A', fixture('a'));
    final b = library.add('B', fixture('b'));
    expect(library.selected, b);
    library.select(a);
    expect(library.selected, a);
    library.removeSelected();
    expect(library.selected, b);
    expect(library.items.length, 1);
    library.removeSelected();
    expect(library.selected, isNull);
  });
  test('identical config is not duplicated', () {
    final library = ProfileLibrary();
    final a = library.add('A', fixture('a'));
    expect(library.add('B', fixture('a')), a);
    expect(library.items.length, 1);
  });
  test('invalid profiles leave selection unchanged', () {
    final library = ProfileLibrary();
    final a = library.add('A', fixture('a'));
    expect(() => library.add('invalid', '{}'), throwsFormatException);
    expect(library.selected, a);
  });
  test('limit bounds memory', () {
    final library = ProfileLibrary();
    for (var i = 0; i < ProfileLibrary.maxProfiles; i++) {
      library.add('Profile $i', fixture('$i'));
    }
    expect(() => library.add('overflow', fixture('overflow')), throwsStateError);
    expect(library.items.length, ProfileLibrary.maxProfiles);
  });
  test('large library retains identity, selection and favorites through batch additions', () {
    final library = ProfileLibrary();
    final selected = library.add('A', fixture('a'));
    library.toggleFavorite(selected);
    final additions = List.generate(150, (i) => LocalProfile('Server $i', fixture('$i')));
    expect(library.addBatch(additions), 150);
    expect(library.selected, same(selected));
    expect(library.isFavorite(selected), true);
    expect(library.addBatch(additions), 0);
    final restored = ProfileLibrary()..restore(library.snapshot());
    expect(restored.items.length, 151);
    expect(restored.isFavorite(restored.selected!), true);
  });
  test('batch capacity failure leaves original identities and favorites intact', () {
    final library = ProfileLibrary();
    final a = library.add('A', fixture('a'));
    library.toggleFavorite(a);
    final before = library.estimatedStorageBytes;
    expect(() => library.addBatch(List.generate(ProfileLibrary.maxProfiles,
      (i) => LocalProfile('Server $i', fixture('$i')))), throwsStateError);
    expect(library.items, [a]);
    expect(library.selected, same(a));
    expect(library.isFavorite(a), true);
    expect(library.estimatedStorageBytes, before);
    library.removeSelected();
    expect(library.estimatedStorageBytes, ProfileLibrary().estimatedStorageBytes);
  });
  test('storage budget rejects large batches atomically below the count limit', () {
    final library = ProfileLibrary();
    final a = library.add('A', fixture('a'));
    final payload = List.filled(900000, 'x').join();
    final additions = List.generate(31,
      (i) => LocalProfile('Server $i', fixture('$i$payload')));
    expect(() => library.addBatch(additions), throwsStateError);
    expect(library.items, [a]);
    expect(library.selected, same(a));
  });

}
