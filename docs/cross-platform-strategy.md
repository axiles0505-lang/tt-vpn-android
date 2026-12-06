# TT VPN Platform — cross-platform product scope

Decision: 2026-12-06. Replace the Android-only client direction with a shared cross-platform architecture. Preserve the existing Kotlin Android beta and its history.

## Candidate clients
- Primary candidate: https://github.com/KaringX/karing (Flutter, sing-box; GPL v3 or later, no original branding or implied association without consent).
- Review the pinned release, native dependencies, licensing and redistribution obligations before forking. Hiddify's published extended license requires written commercial permission; do not adopt without resolution.
- v2rayNG remains an Android reference only. Do not copy Happ or VPNReal proprietary assets, accounts, credentials or subscriptions.

## Target platforms
- Initial release: Android phones/tablets, iOS/iPadOS, Windows, macOS, Linux.
- Follow-up: Android TV / Google TV, Apple TV (tvOS), compatible home routers, with separate platform tests and distribution decisions. Do not claim universal router or Smart TV compatibility.
- One shared account, subscriptions and device management; independent web cabinet plus Telegram bot and Mini App. Server-verified entitlements, revocation, short-lived device enrollment, no permanent secrets in links.
- Remnawave and Remnashop remain candidate control plane and billing components; verify subscription formats, device identification and enforcement on each platform.
- Keep payment sandbox and production isolated; independent web SBP checkout subject to merchant approval, local law and platform rules. Telegram digital purchases must use Stars inside Telegram.

## Delivery gates
1. Select and pin audited upstream release; publish corresponding source and attribution under applicable licenses, use original TT VPN brand.
2. Build clean Android, Windows, macOS, Linux and iOS test binaries; distinct package IDs, signing keys and release channels.
3. Validate account linking, subscription updates, device limits, traffic routing, reconnects, DNS/IP leak tests and real diagnostics for every supported OS. Never report protection based only on tunnel startup.
4. App Store organization enrollment, Apple VPN API/privacy review and signing/provisioning are mandatory gates for Apple release. Confirm all store policies and distribution restrictions before launch.
5. TV and routers require their own UX and compatibility validation. Public commercial gateways require written provider approval.

Existing personal ProfitServer test VPS is not a commercial deployment target. No new server purchase, deployment, fork, or cross-platform build has been completed by this document.

References:
https://github.com/KaringX/karing/blob/main/LICENSE.md
https://github.com/hiddify/hiddify-app/blob/main/LICENSE.md
https://developer.apple.com/app-store/review/guidelines/
