import 'profile_library.dart';
import 'saved_subscription.dart';
import 'subscription_health.dart';

/// Groups use the identity of canonical library entries, never guess from labels
/// or country flags. Identical configurations can belong to several providers.
/// Snapshot references are indices into the same atomic encrypted library snapshot.
class SubscriptionCatalog {
  static const maxSources = 32;
  final _sources = <Uri, SavedSubscription>{};
  final _members = <Uri, Set<LocalProfile>>{};
  List<SavedSubscription> get sources => List.unmodifiable(_sources.values);
  SavedSubscription? get(Uri uri) => _sources[uri];
  bool isCurrent(SavedSubscription source) => identical(get(source.uri), source);
  bool canAdd(Uri uri) => _sources.containsKey(uri) || _sources.length < maxSources;

  /// Compare warning states in both directions in case the wall clock changes.
  bool deadlinesChanged(DateTime previous, DateTime now) => _sources.values.any(
      (s) => expiryWarning(s, previous) != expiryWarning(s, now));

  /// Preserve the immutable source and profile identities used by a batch.
  /// Membership sets are mutable and must never leak changes into the live catalog.
  SubscriptionCatalog fork() {
    final copy = SubscriptionCatalog();
    for (final source in _sources.values) {
      copy.put(source, members: _members[source.uri] ?? const <LocalProfile>[]);
    }
    return copy;
  }

  void removeProfile(LocalProfile item) {
    for (final group in _members.values) {
      group.remove(item);
    }
  }

  List<LocalProfile> members(SavedSubscription source, ProfileLibrary library) =>
      library.items.where((p) => _members[source.uri]?.contains(p) == true).toList();

  void put(SavedSubscription source, {Iterable<LocalProfile> members = const []}) {
    if (!canAdd(source.uri)) throw StateError('Subscription limit reached');
    _sources[source.uri] = source;
    (_members[source.uri] ??= <LocalProfile>{}).addAll(members);
  }

  /// Replace group membership after a fully validated response only. A partial
  /// response can add members, but cannot retire older ones. Neither operation
  /// deletes profiles from the user's library or another provider's group.
  void refresh(SavedSubscription pending, SavedSubscription updated,
      Iterable<LocalProfile> accepted, {required bool complete}) {
    if (!isCurrent(pending) || pending.uri != updated.uri) {
      throw StateError('Subscription changed');
    }
    final next = accepted.toSet();
    if (next.isEmpty) throw StateError('Empty update');
    if (!complete) next.addAll(_members[pending.uri] ?? const <LocalProfile>{});
    _sources[pending.uri] = updated;
    _members[pending.uri] = next;
  }

  void replace(SavedSubscription previous, SavedSubscription next) {
    if (!isCurrent(previous)) throw StateError('Subscription changed');
    if (previous.uri != next.uri && get(next.uri) != null) {
      throw StateError('Subscription already exists');
    }
    if (previous.uri != next.uri) {
      forget(previous);
      // A replacement URL has unknown ownership until its first refresh.
      // Keep old configurations in the library without the new association.
    }
    put(next);
  }

  void forget(SavedSubscription source) {
    if (!isCurrent(source)) return;
    _sources.remove(source.uri);
    _members.remove(source.uri);
  }

  void clear() { _sources.clear(); _members.clear(); }

  List<Object?> snapshot(ProfileLibrary library) {
    final indexes = {for (final (i, p) in library.items.indexed) p: i};
    return [for (final source in sources) {
      'source': source.toJson(),
      'members': [for (final p in _members[source.uri] ?? <LocalProfile>{})
        if (indexes.containsKey(p)) indexes[p]!],
    }];
  }

  void restore(Object? raw, ProfileLibrary library) {
    if (raw is! List || raw.length > maxSources) {
      throw const FormatException('Invalid subscriptions');
    }
    final staged = SubscriptionCatalog();
    final items = library.items;
    for (final entry in raw) {
      if (entry is! Map || entry['members'] is! List) {
        throw const FormatException('Invalid subscription group');
      }
      final source = SavedSubscription.fromJson(entry['source']);
      if (staged.get(source.uri) != null) throw const FormatException('Duplicate subscription');
      final refs = entry['members'] as List;
      if (refs.length > items.length || refs.any((i) => i is! int || i < 0 || i >= items.length)) {
        throw const FormatException('Invalid subscription membership');
      }
      staged.put(source, members: refs.cast<int>().map((i) => items[i]));
    }
    clear();
    _sources.addAll(staged._sources);
    _members.addAll(staged._members);
  }
}
