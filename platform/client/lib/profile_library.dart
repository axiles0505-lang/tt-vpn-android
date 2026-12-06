import 'dart:convert';
import 'profile.dart';

class LocalProfile {
  final String label;
  final String config;
  const LocalProfile(this.label, this.config);
}

class ProfileLibrary {
  static const maxProfiles = 200;
  // Budget the escaped JSON representation, not just the raw config.
  // Reserve room in the native 32 MiB store for metadata and preferences.
  static const maxLibraryBytes = 25 * 1024 * 1024;
  static const maxSnapshotBytes = 32 * 1024 * 1024;

  final List<LocalProfile> _items = [];
  final Map<String, LocalProfile> _byConfig = {};
  final Set<LocalProfile> _favorites = {};
  LocalProfile? _selected;
  int _bytes = 64; // Envelope and selection index.

  bool isFavorite(LocalProfile item) => _favorites.contains(item);
  void toggleFavorite(LocalProfile item) {
    if (!_items.contains(item)) throw ArgumentError('Unknown profile');
    if (!_favorites.remove(item)) _favorites.add(item);
  }
  List<LocalProfile> get items => List.unmodifiable(_items);
  LocalProfile? get selected => _selected;
  int get estimatedStorageBytes => _bytes;

  // Reserve the favorite field even when false, so toggling cannot exceed budget.
  static int _entryBytes(LocalProfile item) => utf8.encode(jsonEncode({
    'label': item.label, 'config': item.config, 'favorite': true,
  })).length + 1;

  LocalProfile add(String name, String config) {
    final value = validateLocalProfile(config);
    if (utf8.encode(value).length > 1024 * 1024) {
      throw const FormatException('Canonical profile is too large');
    }
    final existing = _byConfig[value];
    if (existing != null) {
      _selected = existing;
      return existing;
    }
    if (_items.length >= maxProfiles) throw StateError('Maximum profile count');
    final label = name.replaceAll(RegExp(r'[\x00-\x1f\x7f]'), '').trim();
    final item = LocalProfile(label.isEmpty ? 'VPN profile' :
      String.fromCharCodes(label.runes.take(60)), value);
    final cost = _entryBytes(item);
    if (_bytes + cost > maxLibraryBytes) throw StateError('Profile storage budget exceeded');
    _items.add(item);
    _byConfig[value] = item;
    _bytes += cost;
    _selected = item;
    return item;
  }

  /// Immutable profiles are shared across staging copies. No repeated JSON
  /// parsing of existing profiles, and session-only measurements keep identity.
  ProfileLibrary fork() => ProfileLibrary()..replaceFrom(this);

  void replaceFrom(ProfileLibrary staged) {
    if (identical(this, staged)) return;
    _items..clear()..addAll(staged._items);
    _byConfig..clear()..addAll(staged._byConfig);
    _favorites..clear()..addAll(staged._favorites);
    _selected = staged._selected;
    _bytes = staged._bytes;
  }

  /// Commit a batch atomically, retaining selection, favorites and identity.
  int addBatch(Iterable<LocalProfile> profiles) {
    final staged = fork();
    final oldSelected = staged.selected;
    final before = staged._items.length;
    for (final profile in profiles) {
      staged.add(profile.label, profile.config);
    }
    if (oldSelected != null) staged.select(oldSelected);
    else if (staged._items.isNotEmpty) staged.select(staged._items.first);
    replaceFrom(staged);
    return _items.length - before;
  }

  Map<String, Object?> snapshot() => {
    'version': 1,
    'items': _items.map((item) => {'label': item.label, 'config': item.config,
      if (isFavorite(item)) 'favorite': true}).toList(),
    'selected': _selected == null ? null : _items.indexOf(_selected!),
  };

  /// Restore atomically after validating the entire stored snapshot.
  void restore(Object? data) {
    if (data is! Map || data['version'] != 1 || data['items'] is! List) {
      throw const FormatException('Invalid profile storage');
    }
    final entries = data['items'] as List;
    if (entries.length > maxProfiles) throw const FormatException('Too many stored profiles');
    final restored = ProfileLibrary();
    for (final entry in entries) {
      if (entry is! Map || entry['label'] is! String || entry['config'] is! String) {
        throw const FormatException('Invalid stored profile');
      }
      if (entry['favorite'] != null && entry['favorite'] is! bool) {
        throw const FormatException('Invalid favorite');
      }
      final item = restored.add(entry['label'] as String, entry['config'] as String);
      if (entry['favorite'] == true) restored._favorites.add(item);
    }
    if (restored._items.length != entries.length) {
      throw const FormatException('Duplicate stored profiles');
    }
    final selected = data['selected'];
    if (entries.isEmpty ? selected != null :
        selected is! int || selected < 0 || selected >= entries.length) {
      throw const FormatException('Invalid selected profile');
    }
    restored._selected = selected is int ? restored._items[selected] : null;
    replaceFrom(restored);
  }

  void select(LocalProfile item) {
    if (!_items.contains(item)) throw ArgumentError('Unknown profile');
    _selected = item;
  }

  void removeSelected() {
    final item = _selected;
    if (item == null) return;
    _favorites.remove(item);
    _items.remove(item);
    _byConfig.remove(item.config);
    _bytes -= _entryBytes(item);
    _selected = _items.isEmpty ? null : _items.first;
  }
}
