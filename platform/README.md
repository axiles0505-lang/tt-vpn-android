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
