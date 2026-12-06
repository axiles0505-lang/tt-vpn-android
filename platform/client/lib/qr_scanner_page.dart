import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'language.dart';

/// Explicitly opened camera; scanner owns its lifecycle and returns one payload.
/// No image upload, raw QR logging or automatic network access.
class QrScannerPage extends StatefulWidget {
  const QrScannerPage({super.key});
  @override
  State<QrScannerPage> createState() => _QrScannerPageState();
}

class _QrScannerPageState extends State<QrScannerPage> {
  bool _completed = false;

  void _detect(BarcodeCapture capture) {
    if (!mounted || _completed || ModalRoute.of(context)?.isCurrent != true) return;
    for (final code in capture.barcodes) {
      final raw = code.rawValue;
      if (code.format != BarcodeFormat.qrCode || raw == null || raw.trim().isEmpty) continue;
      _completed = true;
      Navigator.of(context).pop(raw);
      return;
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(tt('Сканировать QR-код', 'Scan QR code'))),
    body: Column(children: [
      Padding(padding: const EdgeInsets.all(16), child: Text(tt(
        'Наведите камеру на QR-код подписки или сервера. Содержимое будет проверено перед добавлением.',
        'Point the camera at a subscription or server QR code. Its contents will be checked before import.'))),
      Expanded(child: MobileScanner(
        onDetect: _detect,
        errorBuilder: (context, error) => Center(child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(tt('Камера недоступна. Проверьте разрешение камеры или используйте импорт по ссылке.',
            'Camera unavailable. Check camera permission or use URL import.'),
            textAlign: TextAlign.center))),
      )),
      SafeArea(child: TextButton(onPressed: () => Navigator.pop(context),
        child: Text(tt('Отмена', 'Cancel')))),
    ]),
  );
}
