# TT VPN for Android

Native Android VPN client foundation for the TT VPN project.

## Current status

This first stage establishes the Android app shell and branded connection screen. It is **not yet a working VPN tunnel**: no traffic is routed through a VPN server at this stage.

## Stack

- Kotlin
- Jetpack Compose + Material 3
- Android Gradle Plugin
- GitHub Actions debug APK build

## Build

Open this repository in Android Studio and run the `app` configuration. The GitHub Actions workflow also builds a debug APK.

## Roadmap

1. Branded Android app shell
2. Integrate a maintained WireGuard Android tunnel implementation
3. Add a real VPN gateway and secure configuration delivery
4. Add connection state, diagnostics, and leak/failure testing
5. Add account and Premium features after the core tunnel is reliable

## Security

Never commit private keys, server credentials, or user VPN configurations. A production VPN needs strong encryption, explicit user consent, clear privacy disclosures, and tested failure handling.
