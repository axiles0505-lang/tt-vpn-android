import 'profile_library.dart';
import 'smart_connect.dart';

enum ServerSort { favorites, name, response }

/// A flag is provider/user metadata, never a geolocation measurement.
String? profileCountryFlag(String label) {
  final runes = label.runes.toList();
  bool regional(int n) => n >= 0x1f1e6 && n <= 0x1f1ff;
  for (var i = 0; i + 1 < runes.length; i++) {
    if (regional(runes[i]) && regional(runes[i + 1])) {
      return String.fromCharCodes(runes.sublist(i, i + 2));
    }
  }
  return null;
}

List<LocalProfile> visibleServers(ProfileLibrary library, SmartConnectHistory history,
    {String search = '', bool favoritesOnly = false, ServerSort sort = ServerSort.favorites,
    String? flag, DateTime? now}) {
  final query = search.trim().toLowerCase();
  final time = now ?? DateTime.now();
  final all = library.items;
  final order = {for (var i = 0; i < all.length; i++) all[i]: i};
  final items = all.where((item) =>
    item.label.toLowerCase().contains(query) &&
    (!favoritesOnly || library.isFavorite(item)) &&
    (flag == null || profileCountryFlag(item.label) == flag)).toList();
  items.sort((a, b) {
    if (sort == ServerSort.favorites) {
      final result = (library.isFavorite(b) ? 1 : 0).compareTo(library.isFavorite(a) ? 1 : 0);
      if (result != 0) return result;
    } else if (sort == ServerSort.response) {
      final x = history.median(a, now: time);
      final y = history.median(b, now: time);
      if (x != null && y == null) return -1;
      if (x == null && y != null) return 1;
      if (x != null && y != null) {
        final result = x.compareTo(y);
        if (result != 0) return result;
      }
    }
    String name(LocalProfile item) {
      final flag = profileCountryFlag(item.label);
      return (flag == null ? item.label : item.label.replaceFirst(flag, '')).trim().toLowerCase();
    }
    final result = name(a).compareTo(name(b));
    // Use library order, not confidential configuration text, for exact ties.
    return result != 0 ? result : order[a]!.compareTo(order[b]!);
  });
  return items;
}
