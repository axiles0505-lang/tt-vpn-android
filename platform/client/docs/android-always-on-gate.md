# Android Always-on / Kill Switch acceptance gate

The pinned native SDK declares SUPPORTS_ALWAYS_ON=false. Keep this opt-out until the restart path is implemented and validated. A connected tunnel, HTTPS check or saved preference is not a Kill Switch.

Implemented foundation:
- Read Android API 29+ VpnService.isAlwaysOn and isLockdownEnabled on the active service; unknown if there is no active service or no supported API.
- System VPN settings entry point. No privileged settings writes.
- Staged AlwaysOnConfigStore (AES-GCM, Android Keystore, atomic no-backup file, after unlock only); not currently called or copied into the SDK.
- Staged native lifecycle transformation: exact live configuration captured on successful start, system-only restoration requires OS Always-on and an existing encrypted profile, and explicit stop/revocation attempt to invalidate restart storage. CI checks the patch anchors against the pinned SDK without installing it. This is not compiled or activated; consent wiring, robust invalidation and error handling are still required.

Required integration before opt-in:
1. Persist the exact effective configuration only after explicit restart consent and validated native start, preserving per-app routing. Never restart a different or stale profile. Invalidate before changing routing, deleting profiles, reset or permission revocation.
2. Handle the Android-initiated service start without a Flutter activity, initialize the pinned core, validate the saved configuration, and enter foreground promptly. Never accept configurations in external Intents. Fail closed if storage is missing, invalid or locked.
3. Define clear stop/reconnect behavior under system Always-on; never override user revocation or another VPN. Make the native service report actual protection, not an optimistic UI state.
4. Inform the user that lockdown can block excluded apps and internet access while the VPN is down, and that Android settings control enabling/disabling it.
5. Native compile and physical Samsung tests: permission revoked, manual stop, widget stop, process death, reboot before and after unlock, missing/corrupt storage, server outage, Wi-Fi/mobile switch, IPv4/IPv6/DNS leaks, split-tunnel, app upgrade and uninstall. Verify traffic is blocked outside the VPN with lockdown enabled.
6. Only after these pass, change the manifest metadata and expose the feature as supported. Verify recovery instructions and ordinary operation with Always-on off.

Official API: https://developer.android.com/reference/android/net/VpnService
Lifecycle: https://developer.android.com/develop/connectivity/vpn
