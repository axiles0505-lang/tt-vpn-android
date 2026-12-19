// Local synthetic provider. Never load system roots, use a real key or
// keep the temporary files around while the test uses the TLS contexts.
import 'dart:io';

Future<(HttpServer, SecurityContext)> openLocalHttps() async {
  final temp = await Directory.systemTemp.createTemp('tt-subscription-');
  try {
    final cert = '${temp.path}/certificate.pem';
    final key = '${temp.path}/key.pem';
    final result = await Process.run('openssl', [
      'req',
      '-x509',
      '-newkey',
      'rsa:2048',
      '-nodes',
      '-days',
      '1',
      '-subj',
      '/CN=127.0.0.1',
      '-addext',
      'subjectAltName=IP:127.0.0.1',
      '-keyout',
      key,
      '-out',
      cert,
    ]);
    if (result.exitCode != 0)
      throw StateError('Cannot create a local TLS fixture');
    final server = SecurityContext()
      ..useCertificateChain(cert)
      ..usePrivateKey(key);
    final client = SecurityContext(withTrustedRoots: false)
      ..setTrustedCertificates(cert);
    return (
      await HttpServer.bindSecure(InternetAddress.loopbackIPv4, 0, server),
      client,
    );
  } finally {
    await temp.delete(recursive: true);
  }
}
