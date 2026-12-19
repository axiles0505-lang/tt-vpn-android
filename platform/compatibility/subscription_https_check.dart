// Exercise the production reader and Dart's TLS/HTTP stack on loopback only.
// The test overrides just socket creation. No Android bridge or tunnel runs.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import '../client/lib/subscription_import.dart';

const _limit = Duration(seconds: 6);
const _entry = 'hy2://synthetic@demo.invalid:443#Пример';
final _address = InternetAddress.loopbackIPv4;
final _endpoint = Uri.https('127.0.0.1', '/list');

enum _Case {
  plain,
  chunked,
  compressed,
  oversized,
  range,
  partial,
  shortBody,
  redirect,
  stalled,
  retry,
}

void _check(bool ok, String reason) {
  if (!ok) throw StateError(reason);
}

Future<void> _exercise(
  _Case scenario,
  int listenerPort,
  StreamIterator<HttpRequest> requests,
  SecurityContext clientContext,
) async {
  final client = HttpClient(context: clientContext);
  var connections = 0;
  client.findProxy = (_) => 'DIRECT';
  client.connectionFactory = (uri, proxy, port) {
    _check(
      uri == _endpoint && proxy == null && port == null && connections == 0,
      'Unexpected destination or additional connection',
    );
    connections++;
    return SecureSocket.startConnect(
      _address,
      listenerPort,
      context: clientContext,
    );
  };
  final stop = Completer<void>();
  final bytes = utf8.encode(_entry);

  Future<void> respond() async {
    _check(await requests.moveNext(), 'Listener closed unexpectedly');
    final request = requests.current;
    _check(
      request.method == 'GET' &&
          request.uri.toString() == '/list' &&
          request.headers[HttpHeaders.authorizationHeader] == null &&
          request.headers[HttpHeaders.cookieHeader] == null,
      'Unexpected request',
    );
    final response = request.response;
    if (scenario == _Case.shortBody || scenario == _Case.stalled) {
      // Keep a complete, parseable record but deliberately omit the rest
      // of the advertised list. HttpResponse normally forbids doing so.
      final peer = await response.detachSocket(writeHeaders: false);
      try {
        final closed = peer.drain<void>();
        peer.add(
          ascii.encode(
            'HTTP/1.1 200 OK\r\nContent-Length: ${bytes.length + 100}\r\n\r\n',
          ),
        );
        peer.add(bytes);
        await peer.flush();
        if (scenario == _Case.stalled) {
          stop.complete();
          // The client must release the connection without a final chunk.
          await closed.timeout(_limit);
        } else {
          await peer.close();
          await closed.timeout(_limit);
        }
      } finally {
        peer.destroy();
      }
      return;
    }
    response.headers.set(
      'Subscription-Userinfo',
      'upload=1; download=2; total=50',
    );
    List<int> body = bytes;
    switch (scenario) {
      case _Case.chunked:
        response.headers.chunkedTransferEncoding = true;
        response.add(body.sublist(0, body.length - 1));
        await response.flush();
        body = body.sublist(body.length - 1);
      case _Case.compressed:
      case _Case.oversized:
        response.headers.set('Content-Encoding', 'gzip');
        body = gzip.encode(
          scenario == _Case.oversized
              ? utf8.encode(_entry + ' ' * (1024 * 1024))
              : body,
        );
      case _Case.range:
        response.headers.set(
          'Content-Range',
          'bytes 0-${body.length - 1}/${body.length + 100}',
        );
      case _Case.partial:
        response.statusCode = HttpStatus.partialContent;
      case _Case.redirect:
        response.statusCode = HttpStatus.found;
        response.headers.set('Location', '/unexpected');
      default:
        break;
    }
    if (scenario != _Case.chunked) response.contentLength = body.length;
    response.add(body);
    await response.close();
  }

  try {
    Future<void> download() async {
      final expectList = const {
        _Case.plain,
        _Case.compressed,
        _Case.chunked,
        _Case.retry,
      }.contains(scenario);
      try {
        final batch = await fetchSubscriptionBatch(
          _endpoint,
          cancelled: stop.future,
        );
        _check(
          expectList &&
              batch.profiles.single.label == 'Пример' &&
              batch.skipped == 0 &&
              batch.usage?.used == 3,
          'Unexpected import',
        );
      } on FormatException {
        _check(scenario == _Case.oversized, 'Unexpected format failure');
      } on HttpException {
        _check(
          !expectList && scenario != _Case.oversized,
          'Unexpected HTTP failure',
        );
        if (scenario == _Case.stalled) {
          _check(stop.isCompleted, 'Failed before stop');
        }
      }
    }

    await Future.wait<void>([
      respond(),
      HttpOverrides.runZoned(download, createHttpClient: (_) => client),
    ], eagerError: true).timeout(_limit);
    _check(connections == 1, 'Expected one connection');
  } finally {
    client.close(force: true);
  }
}

Future<void> main() async {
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
    _check(result.exitCode == 0, 'Could not create ephemeral TLS fixture');
    final server = SecurityContext()
      ..useCertificateChain(cert)
      ..usePrivateKey(key);
    final client = SecurityContext(withTrustedRoots: false)
      ..setTrustedCertificates(cert);
    // Keep the same endpoint across the interruption and the retry.
    final listener = await HttpServer.bindSecure(_address, 0, server);
    final requests = StreamIterator(listener);
    try {
      for (final scenario in _Case.values) {
        await _exercise(scenario, listener.port, requests, client);
        stdout.writeln('Loopback HTTPS passed ${scenario.name}');
      }
    } finally {
      await requests.cancel();
      await listener.close(force: true);
    }
  } finally {
    await temp.delete(recursive: true);
  }
}
