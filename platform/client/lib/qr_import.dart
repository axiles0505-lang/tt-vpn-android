import 'subscription_import.dart';
import 'subscription_batch.dart';

class QrImport {
  final Uri? url;
  final SubscriptionBatch? batch;
  const QrImport.url(Uri value) : url = value, batch = null;
  const QrImport.batch(SubscriptionBatch value) : batch = value, url = null;
}

/// QR data is untrusted. Never fetch, log or launch it here.
QrImport parseQrImport(String raw) {
  final input = raw.trim();
  if (input.isEmpty || input.length > 8192) {
    throw const FormatException('Unsupported QR payload size');
  }
  if (input.toLowerCase().startsWith('https:')) {
    return QrImport.url(validateSubscriptionUrl(input));
  }
  final batch = parseSubscriptionBatch(input);
  if (batch.profiles.isEmpty || batch.skipped != 0) {
    throw const FormatException('Unsupported QR profile');
  }
  return QrImport.batch(batch);
}
