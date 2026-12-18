import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/profile_library.dart';
import 'package:tt_vpn/saved_subscription.dart';
import 'package:tt_vpn/subscription_catalog.dart';

String config(String host) => jsonEncode({'inbounds': [{'type': 'tun'}],
  'outbounds': [{'type': 'hysteria2', 'server': host, 'password': 'test-only'}]});

void main() {
  test('removing a shared profile from a draft leaves both live groups intact', () {
    final library = ProfileLibrary();
    final a = library.add('A', config('a.invalid'));
    final b = library.add('B', config('b.invalid'));
    final x = SavedSubscription(Uri.parse('https://x.invalid/sub'));
    final y = SavedSubscription(Uri.parse('https://y.invalid/sub'));
    final original = SubscriptionCatalog()..put(x, members: [a, b])..put(y, members: [a]);
    final draft = original.fork()..removeProfile(a)..put(y, members: [b]);
    expect(draft.isCurrent(x), isTrue);
    expect(draft.members(x, library), [b]);
    expect(draft.members(y, library), [b]);
    expect(original.members(x, library), [a, b]);
    expect(original.members(y, library), [a]);
  });
  test('multiple sources, shared server, round-trip encrypted snapshot indices', () {
    final library = ProfileLibrary();
    final a = library.add('A', config('a.example'));
    final b = library.add('B', config('b.example'));
    final x = SavedSubscription(Uri.parse('https://x.example/sub'));
    final y = SavedSubscription(Uri.parse('https://y.example/sub'));
    final catalog = SubscriptionCatalog()..put(x, members: [a, b])..put(y, members: [b]);
    final restored = ProfileLibrary()..restore(library.snapshot());
    final copy = SubscriptionCatalog()..restore(catalog.snapshot(library), restored);
    expect(copy.sources.length, 2);
    expect(copy.members(copy.sources.first, restored).map((p) => p.label), ['A', 'B']);
    expect(copy.members(copy.sources.last, restored).single.label, 'B');
    copy.forget(copy.sources.first);
    expect(restored.items.length, 2);
    expect(copy.members(copy.sources.single, restored).single.label, 'B');
    restored.select(restored.items.last);
    restored.removeSelected();
    expect(copy.members(copy.sources.single, restored), isEmpty);
    final empty = SubscriptionCatalog()..restore(copy.snapshot(restored), restored);
    expect(empty.members(empty.sources.single, restored), isEmpty);
  });
  test('editing URL disassociates old members and rejects duplicate URLs', () {
    final library = ProfileLibrary();
    final a = library.add('A', config('a.example'));
    final x = SavedSubscription(Uri.parse('https://x.example/sub'));
    final y = SavedSubscription(Uri.parse('https://y.example/sub'));
    final catalog = SubscriptionCatalog()..put(x, members: [a])..put(y);
    expect(() => catalog.replace(x, y), throwsStateError);
    final changed = SavedSubscription(Uri.parse('https://z.example/sub'));
    catalog.replace(x, changed);
    expect(catalog.members(changed, library), isEmpty);
    expect(library.items.single, a);
  });
  test('reject corrupt membership without changing existing catalog', () {
    final lib = ProfileLibrary();
    final x = SavedSubscription(Uri.parse('https://x.example/sub'));
    final catalog = SubscriptionCatalog()..put(x);
    expect(() => catalog.restore([{'source': x.toJson(), 'members': [1]}], lib), throwsFormatException);
    expect(catalog.sources.single, x);
  });

  test('complete update retires only stale membership, even for shared favorites', () {
    final library = ProfileLibrary();
    final a = library.add('A', config('a.example'));
    final b = library.add('B', config('b.example'));
    library.toggleFavorite(a);
    library.select(a);
    final x = SavedSubscription(Uri.parse('https://x.example/sub'));
    final y = SavedSubscription(Uri.parse('https://y.example/sub'));
    final catalog = SubscriptionCatalog()..put(x, members: [a])..put(y, members: [a]);
    final partial = x.succeeded(DateTime.utc(2026));
    catalog.refresh(x, partial, [b], complete: false);
    expect(catalog.members(partial, library), [a, b]);
    final next = partial.succeeded(DateTime.utc(2027));
    expect(() => catalog.refresh(x, next, [b], complete: true), throwsStateError);
    expect(() => catalog.refresh(partial, next, [], complete: true), throwsStateError);
    catalog.refresh(partial, next, [b], complete: true);
    expect(catalog.members(next, library), [b]);
    expect(catalog.members(y, library), [a]);
    expect(library.isFavorite(a), isTrue);
    expect(library.selected, same(a));
  });
}
