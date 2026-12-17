# TT VPN Platform integration workspace

This branch preserves the existing Android beta in its original paths. The upstream checkout helper prepares separate reference directories without modifying the Android client, installing software, or deploying any service.

## Source revisions verified via upstream repository metadata

| Project | Revision | Role |
|---|---|---|
| Karing | abe1aad041e4e7188816b6f8be8ed63c057a55e7 | Flutter client candidate |
| Remnawave | 4bb843e754d7084633ce603061c3821b73d81de3 | Control plane candidate |
| Remnashop | 8a1c0301cacce0f59d8b8c81dd50e870d2fd37bb | Subscription and billing candidate |

These are inspected source revisions, not certified production releases. Recheck release stability and dependency provenance before building.

## Source audit

- Karing pubspec at pinned revision: 1.2.27+3005, Flutter >=3.44.0, Dart >=3.12.2 <4.0.0. The dependency override for vpn_service points to ../vpn-service/. Resolve and pin this separate dependency before attempting a reproducible build.
- Karing license at pinned revision: GPL-3.0-or-later with restriction on using the original name or implying association. Keep attribution and corresponding source, replace upstream branding, review all third-party dependencies and assets.
- Remnashop license at pinned revision: MIT; preserve notices. Its README describes a Remnawave-based sales platform.
- Remnawave license file was not found at LICENSE or LICENSE.md through the connector. Confirm exact license and obligations before importing or modifying its code.
- Karing uses its own modified sing-box core. Verify native binaries, build inputs, privacy settings, telemetry and software supply chain before release.
- Do not use proprietary VPNReal assets, credentials, subscription URLs, or user data.

## First integration test

Use isolated test accounts, a provider-approved staging host and sandbox payments. Confirm one account can enroll, renew, revoke and recover devices without leaking secrets. Verify subscription payload compatibility and versioned API contracts between the three components. Do not charge users or deploy on the existing personal-use ProfitServer VPS.

Acceptance gates:
1. Reproducible source checkouts and license inventory.
2. Clean upstream client builds on Android and Windows, then Linux, macOS and iOS/iPadOS. TV and routers are later targets.
3. TT VPN branding, own package IDs, distinct signing keys, accessible interface and truthful connection status.
4. Integration tests for subscription state, device limits, expiry, cancellation and reconnection.
5. Telegram bot/Mini App and web cabinet. Digital purchases within Telegram use Stars; independent web SBP checkout subject to merchant eligibility and policy review.
6. Real-device routing, DNS/IPv6, privacy and connection reliability tests before release.

Status: source references pinned and checkout script authored; upstream repositories not imported or built, no service deployed, no live payments. The existing Android app remains on main.

## Updated client decision
Karing is not currently a reproducible public source build: its required vpn-service repository is unavailable. References: https://github.com/KaringX/karing/issues/1460 and https://github.com/KaringX/karing/issues/1528.

Use the experimental Flutter host in client/ and the GPL-3.0 sing_box_flutter SDK pinned to ff0da8c226f06208b90f7f8489865917dd2cce7e. Upstream documents Android, Windows, Linux, iOS and macOS native support; no tvOS support established. Source: https://github.com/idy/sing-box-flutter/tree/ff0da8c226f06208b90f7f8489865917dd2cce7e. The new host accepts locally supplied sing-box JSON and never bundles credentials. Structural profile tests are included, but they do not prove traffic forwarding or privacy. Apple requires a signed Packet Tunnel extension and app group; desktop platforms require their own native packaging and permissions. Review GPL compliance and App Store distribution compatibility before release.

Remnawave license confirmed at the pinned revision in the file LICENCE (AGPL-3.0); Remnashop remains MIT at its pinned revision. These components are not deployed or integrated yet.

The previous Karing checkout is retained as a reference only, not a required build dependency. No existing Android application files were replaced.

## December 17 · test storefront

[Web and Telegram trial](billing/SHOP.md) now exercises two checkout channels and one entitlement with simulated provider events. See the trial notes for current status and remaining checks. The older strategy notes describe the target deployment. No live integrations are enabled.
