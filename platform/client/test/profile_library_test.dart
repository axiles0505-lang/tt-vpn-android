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
    for (var i = 0; i < 20; i++) {
      library.add('Profile $i', fixture('$i'));
    }
    expect(() => library.add('overflow', fixture('overflow')), throwsStateError);
    expect(library.items.length, 20);
  });
}
