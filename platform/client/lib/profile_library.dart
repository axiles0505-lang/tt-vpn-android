import 'profile.dart';

class LocalProfile {
  final String label;
  final String config;
  const LocalProfile(this.label, this.config);
}

class ProfileLibrary {
  final List<LocalProfile> _items = [];
  LocalProfile? _selected;
  final Set<LocalProfile> _favorites = {};
  bool isFavorite(LocalProfile item) => _favorites.contains(item);
  void toggleFavorite(LocalProfile item) {
    if (!_items.contains(item)) throw ArgumentError('Unknown profile');
    if (!_favorites.remove(item)) _favorites.add(item);
  }
  List<LocalProfile> get items => List.unmodifiable(_items);
  LocalProfile? get selected => _selected;

  LocalProfile add(String name, String config) {
    final value = validateLocalProfile(config);
    for (final item in _items) {
      if (item.config == value) {
        _selected = item;
        return item;
      }
    }
    if (_items.length >= 20) throw StateError('Maximum 20 profiles');
    final label = name.replaceAll(RegExp(r'[\x00-\x1f\x7f]'), '').trim();
    final item = LocalProfile(label.isEmpty ? 'VPN profile' :
      String.fromCharCodes(label.runes.take(60)), value);
    _items.add(item);
    _selected = item;
    return item;
  }

  /// Commit a batch atomically, retaining the current selection and skipping
  /// duplicates. A capacity failure must not partially replace the library.
  int addBatch(Iterable<LocalProfile> profiles) {
    final staged = ProfileLibrary()..restore(snapshot());
    final oldSelected = staged.selected;
    final before = staged.items.length;
    for (final profile in profiles) {
      staged.add(profile.label, profile.config);
    }
    if (oldSelected != null) staged.select(oldSelected);
    else if (staged.items.isNotEmpty) staged.select(staged.items.first);
    restore(staged.snapshot());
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
    if (entries.length > 20) throw const FormatException('Too many stored profiles');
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
    if (restored.items.length != entries.length) {
      throw const FormatException('Duplicate stored profiles');
    }
    final selected = data['selected'];
    if (entries.isEmpty ? selected != null :
        selected is! int || selected < 0 || selected >= entries.length) {
      throw const FormatException('Invalid selected profile');
    }
    _items..clear()..addAll(restored.items);
    _favorites..clear()..addAll(restored._favorites);
    _selected = selected is int ? _items[selected] : null;
  }

  void select(LocalProfile item) {
    if (!_items.contains(item)) throw ArgumentError('Unknown profile');
    _selected = item;
  }

  void removeSelected() {
    _favorites.remove(_selected);
    _items.remove(_selected);
    _selected = _items.isEmpty ? null : _items.first;
  }
}
