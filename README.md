# TT VPN for Android

Native Android VPN client foundation for TT VPN.

## Current status

- Android app shell and branded Compose screen are in place.
- The official WireGuard Android tunnel library is integrated as a dependency.
- Android's WireGuard VPN service is registered in the manifest.
- A WireGuardController adapter parses a server-issued WireGuard profile and controls the tunnel.
- A real server profile and secure profile-delivery service are not configured yet. The app does not currently establish a VPN connection.

## Stack

- Kotlin
- Jetpack Compose + Material 3
- Official WireGuard Android tunnel library (com.wireguard.android:tunnel)
- GitHub Actions debug APK build

## Build

Open the repository in Android Studio and run the app configuration. GitHub Actions builds a debug APK on pushes and pull requests.

## Next milestones

1. Build and verify the Android APK.
2. Implement the Android VPN permission flow and connect/disconnect UI.
3. Provision a test VPN gateway and deliver profiles securely.
4. Test tunnel routing, DNS, IPv4/IPv6 behavior, reconnects, and failure handling.
5. Add accounts and Premium features only after core connectivity is reliable.

## Security

Never commit private keys, server credentials, or user VPN profiles. A production VPN needs strong encryption, explicit user consent, clear privacy disclosures, secure key handling, and tested failure behavior.

The WireGuard tunnel library is licensed under Apache-2.0. See the upstream project and dependency metadata for license details.
