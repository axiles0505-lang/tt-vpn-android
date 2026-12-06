/// Local, bounded diagnostic history. No server address, profile, credentials,
/// DNS names, native message strings or external IPs are stored here.
enum DiagnosticKind {
  disconnected, connecting, connected, disconnecting, error,
  engineUnavailable, httpsPassed, httpsFailed,
}

class DiagnosticEntry {
  final DateTime at;
  final DiagnosticKind kind;
  final int? responseMs;
  const DiagnosticEntry(this.at, this.kind, {this.responseMs});
}

class DiagnosticJournal {
  final List<DiagnosticEntry> _entries = [];
  List<DiagnosticEntry> get entries => List.unmodifiable(_entries.reversed);
  void add(DiagnosticKind kind, {DateTime? at, int? responseMs}) {
    _entries.add(DiagnosticEntry(at ?? DateTime.now(), kind,
      responseMs: kind == DiagnosticKind.httpsPassed ? responseMs : null));
    if (_entries.length > 100) _entries.removeAt(0);
  }
  void clear() => _entries.clear();
}
