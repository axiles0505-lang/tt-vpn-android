/// Foreground, opt-in recovery. Only known startup and network path failures are retryable.
/// Explicit disconnect, permission revocation and cleanup errors are not.
class RecoveryPolicy {
  static const delays = [Duration(seconds: 2), Duration(seconds: 5), Duration(seconds: 10)];
  bool _armed = false;
  int _used = 0;
  bool get armed => _armed;
  int get attempts => _used;
  void arm() { _armed = true; _used = 0; }
  void cancel() { _armed = false; }

  bool retryable(String? message) => const {
    'The native core could not start the VPN. Check the configuration and Android VPN permission.',
    'The native core did not establish the Android VPN tunnel.',
    'Android could not start the foreground VPN service. Start it while the app is visible.',
    'Android could not update the VPN network path.',
  }.contains(message);

  Duration? nextDelay(String? message) {
    if (!_armed || !retryable(message) || _used >= delays.length) return null;
    return delays[_used];
  }
  bool consume() {
    if (!_armed || _used >= delays.length) return false;
    _used++;
    // The last permitted start consumes the session. Do not leave manual
    // subscription refresh blocked if this attempt also fails.
    if (_used == delays.length) cancel();
    return true;
  }
}
