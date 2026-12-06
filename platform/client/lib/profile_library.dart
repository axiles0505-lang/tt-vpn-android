import 'profile.dart';

class LocalProfile {
  final String label;
  final String config;
  const LocalProfile(this.label, this.config);
}

class ProfileLibrary {
  final List<LocalProfile> _items = [];
  LocalProfile? _selected;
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

  void select(LocalProfile item) {
    if (!_items.contains(item)) throw ArgumentError('Unknown profile');
    _selected = item;
  }

  void removeSelected() {
    _items.remove(_selected);
    _selected = _items.isEmpty ? null : _items.first;
  }
}
