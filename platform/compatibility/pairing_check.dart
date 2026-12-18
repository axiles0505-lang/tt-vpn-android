import 'dart:convert';
import 'dart:io';
import '../client/lib/portable_backup.dart';
import '../client/lib/profile_library.dart';
import '../client/lib/subscription_batch.dart';
import '../client/lib/subscription_catalog.dart';
import '../client/lib/trial_pairing.dart';

void check(bool value) {
  if (!value) throw StateError('Pairing contract failed');
}

Future<void> main(List<String> args) async {
  final mode = args.single;
  final code = stdin.readLineSync()!;
  final lib = ProfileLibrary();
  final saved = lib.add('Existing',
      parseSubscriptionBatch('hy2://synthetic@demo.invalid:443#Existing').profiles.single.config);
  lib.toggleFavorite(saved);
  final before = jsonEncode(lib.snapshot());
  final client = TrialPairing();
  const failures = {
    'expired': PairingFailure.denied,
    'replay': PairingFailure.denied,
    'revoked': PairingFailure.denied,
    'renewed': PairingFailure.denied,
    'offline': PairingFailure.unavailable,
    'redirect': PairingFailure.unavailable,
    'changed': PairingFailure.changed,
    'reranked': PairingFailure.changed,
    'lost_capacity': PairingFailure.unavailable,
    'malformed': PairingFailure.invalid,
  };
  PairingFailure? failure;
  try {
    final preview = await client.open(code);
    check(preview.profiles.length == 2);
    final staged = lib.fork()..addBatch(preview.profiles);
    check(before == jsonEncode(lib.snapshot()));
    if (mode != 'cancel') {
      await client.confirm(preview);
      lib.replaceFrom(staged);
    }
  } on PairingFailure catch (error) {
    failure = error;
  } finally {
    client.close();
  }
  check(failure == failures[mode]);
  check(identical(lib.selected, saved) && lib.isFavorite(saved));
  if (mode == 'success') {
    check(lib.items.length == 3);
    check(lib.addBatch(lib.items) == 0);
    final payload = utf8.decode(backupPayload(lib, SubscriptionCatalog()));
    check(!payload.contains(code.substring(3)) && !payload.contains('Bearer '));
    check(!RegExp(r'[A-Za-z0-9_-]{43}').hasMatch(payload));
  } else {
    check(before == jsonEncode(lib.snapshot()));
  }
}
