# TT VPN for Android

Native Android VPN client foundation for TT VPN.

## Current status

TT VPN 0.3 supports manual enrollment of one test phone. The app creates a WireGuard identity locally and stores the private key encrypted with an AES-GCM key held in Android Keystore.

1. Open TT VPN and copy the phone's public key.
2. Register that public key as a peer on your gateway and assign it a unique tunnel address.
3. Enter the gateway endpoint (host and port), gateway public key, assigned phone address with prefix, and DNS IP in TT VPN.
4. Tap Connect and approve the Android VPN prompt. The client requests both IPv4 and IPv6 default routes. A local tunnel being up does not confirm a handshake or internet access. Check the handshake and routing on the actual gateway and device.
5. Tap Disconnect to stop the local tunnel. The app remembers the public gateway parameters after a successful local start.

The initial gateway region is the Netherlands. A live gateway, a peer allocation and end-to-end testing are still pending.

## Stack

- Kotlin
- Jetpack Compose + Material 3
- Official WireGuard Android tunnel library (com.wireguard.android:tunnel)
- GitHub Actions debug APK build

## Build

Open the repository in Android Studio and run the app configuration. GitHub Actions builds a debug APK on pushes and pull requests.

## Next milestones

1. Provision the private test gateway and register one device public key.
2. Verify consent, key persistence, handshakes, routing, DNS, IPv4/IPv6 behavior, disconnects, and network handoff on a physical Android device.
3. Add accounts and Premium features only after core connectivity is reliable.

## Security

Never commit private keys, server credentials, or user VPN profiles. A production VPN needs strong encryption, explicit user consent, clear privacy disclosures, secure key handling, and tested failure behavior.

The WireGuard tunnel library is licensed under Apache-2.0. See the upstream project and dependency metadata for license details.
