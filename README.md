# TT VPN for Android

Native Android VPN client foundation for TT VPN.

## Current status

- Android app shell and branded Compose screen are in place.
- The official WireGuard Android tunnel library is integrated as a dependency.
- Android's WireGuard VPN service is registered in the manifest.
- A WireGuardController adapter parses a server-issued WireGuard profile and controls the tunnel.
- Beta 0.3.0 provides a scrollable UI, local WireGuard .conf import, Android VPN consent, and tunnel connect/disconnect controls. Imported profiles are retained in process memory only.
- A test gateway and secure backend profile delivery are not configured. A tunnel marked UP does not prove a successful handshake or protected traffic; real connectivity remains unverified.

## Stack

- Kotlin
- Jetpack Compose + Material 3
- Official WireGuard Android tunnel library (com.wireguard.android:tunnel)
- GitHub Actions debug APK build

## Build

Open the repository in Android Studio and run the app configuration. GitHub Actions builds a debug APK on pushes and pull requests.

## Next milestones

1. Build and install the 0.3.0 Android APK.
2. Verify consent and connect/disconnect with a real test profile.
3. Provision a test VPN gateway and deliver profiles securely.
4. Test tunnel routing, DNS, IPv4/IPv6 behavior, reconnects, and failure handling.
5. Add accounts and Premium features only after core connectivity is reliable.

## Security

Never commit private keys, server credentials, or user VPN profiles. A production VPN needs strong encryption, explicit user consent, clear privacy disclosures, secure key handling, and tested failure behavior.

The WireGuard tunnel library is licensed under Apache-2.0. See the upstream project and dependency metadata for license details.
