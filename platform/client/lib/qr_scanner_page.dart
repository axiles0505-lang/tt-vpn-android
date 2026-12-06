import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:file_selector/file_selector.dart';
import 'dart:async';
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
  bool _choosing = false;
  final controller = MobileScannerController(formats: [BarcodeFormat.qrCode]);

  @override
  void dispose() {
    unawaited(controller.dispose());
    super.dispose();
  }

  Future<void> _gallery() async {
    if (_choosing || _completed) return;
    setState(() => _choosing = true);
    try {
      final file = await openFile(acceptedTypeGroups: const [
        XTypeGroup(label: 'Images', extensions: ['png', 'jpg', 'jpeg', 'webp'],
          mimeTypes: ['image/*']),
      ]);
      if (!mounted || _completed || file == null) return;
      if (await file.length() > 15 * 1024 * 1024) throw StateError('Image too large');
      final capture = await controller.analyzeImage(file.path);
      if (capture != null && mounted) _detect(capture);
      if (!_completed && mounted) throw StateError('No QR');
    } catch (_) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(tt('Не удалось распознать QR-код на изображении.', 'Could not read QR code in image.'))));
    } finally {
      if (mounted) setState(() => _choosing = false);
    }
  }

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
        controller: controller,
        onDetect: _detect,
        errorBuilder: (context, error) => Center(child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(tt('Камера недоступна. Проверьте разрешение камеры или используйте импорт по ссылке.',
            'Camera unavailable. Check camera permission or use URL import.'),
            textAlign: TextAlign.center))),
      )),
      OutlinedButton.icon(onPressed: _choosing ? null : _gallery,
        icon: const Icon(Icons.image_outlined), label: Text(tt('QR из галереи', 'QR from gallery'))),
      SafeArea(child: TextButton(onPressed: () => Navigator.pop(context),
        child: Text(tt('Отмена', 'Cancel')))),
    ]),
  );
}
