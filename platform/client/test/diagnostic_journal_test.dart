import 'package:flutter_test/flutter_test.dart';
import 'package:tt_vpn/diagnostic_journal.dart';

void main() {
  test('journal is bounded, newest first, and can be cleared', () {
    final journal = DiagnosticJournal();
    for (var i = 0; i < 101; i++) {
      journal.add(DiagnosticKind.httpsPassed,
        at: DateTime.utc(2026, 1, 1).add(Duration(seconds: i)), responseMs: i);
    }
    expect(journal.entries.length, 100);
    expect(journal.entries.first.responseMs, 100);
    expect(journal.entries.last.responseMs, 1);
    journal.clear();
    expect(journal.entries, isEmpty);
  });
  test('non-HTTPS events cannot retain response measurements', () {
    final journal = DiagnosticJournal();
    journal.add(DiagnosticKind.error, responseMs: 999);
    expect(journal.entries.single.responseMs, isNull);
  });
}
