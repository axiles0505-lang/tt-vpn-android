# Happ functional parity audit — 2026-12-07

Reference: Android 4.13.0 (GitHub Latest, Nov 27) and 4.14.0 pre-release (Dec 3).
Scope: public documentation and release notes; not a full runtime inspection of proprietary Happ. Do not copy Happ code, branding, credentials or bypass protected subscription restrictions.

Sources:
- https://github.com/Happ-proxy/happ-android/releases
- https://www.happ.su/main/ru/faq/adding-configuration-subscription
- https://www.happ.su/main/ru/faq/ping
- https://www.happ.su/main/ru/dev-docs/app-management
- https://www.happ.su/main/ru/dev-docs/routing
- https://docs.happ-proxy.com/ru/getting-started/premium-functionality
- https://docs.happ-proxy.com/ru/getting-started/api

## Feature matrix / implementation priorities

| Category | TT development branch status | Acceptance work |
| --- | --- | --- |
| Subscriptions: multiple sources, title, URL, intervals, update, collapse | Implemented in source; encrypted snapshot migration, up to 32 sources, shared membership, retention of old configs | Test upgrade, duplicate URLs, corrupt data, update with failed network and concurrent VPN toggle. Auto-refresh remains foreground only; no destructive sync. |
| Provider quota and expiry | Parsed subscription-userinfo | Test against authorized fixtures; missing data remains unknown; not tunnel usage. |
| Server list, selected, favorites, country/search/sort | Present; group expansion and selection added | Verify per-group selection, flags, server protocol labels, collapsed state; group sort and bulk actions. |
| Import | HTTPS, JSON, clipboard, camera QR; manual link input | Add QR gallery, validated deep links, structured per-protocol editor, more share formats. |
| Export | Copy original sing-box JSON, copy URL, file export of one/all | QR export, native share, portable formats, encrypted backups; do not export provider-restricted profiles. |
| Protocols | Hysteria2/VLESS/SS/WireGuard structurally accepted; actual device validation varies | Native build gates for VMess/Trojan/SOCKS5 and full transport compatibility; never silently drop unknown settings. |
| Ping | Actual current-connection HTTPS response only | Separate TCP reachability / ICMP where permitted / per-proxy HTTPS tests; group measurement, timeout, cancellation, sort and per-group targets. Do not label HTTPS time as throughput. |
| Routing | Per-app modes, selected network options, profile JSON | Per-subscription routing, excluded CIDRs/domains, GeoIP/GeoSite rule migration with trusted signed/hash-verified datasets, rule editor, no silent bypass. |
| Network reliability | Opt-in startup retries, fresh HTTPS checks | Network-change tests, real tunnel counters, DNS/IPv6 tests, native lifecycle and Always-on/lockdown acceptance gate. |
| Provider integration | User-approved HTTPS fetching and metadata | Scoped provider title/support link, custom validated user agent, same-origin fallback policy, opt-in device ID only; do not apply remote changes to security settings automatically. |
| Protected subscriptions | Not compatible with Happ crypto/limited links | Officially authorized integration only; no decryption or limits circumvention; implement own signed/encrypted format if needed. |
| Remote control/push | Not implemented | Own authenticated opt-in transport with signatures, replay protection, local consent and audit; no provider arbitrary commands. |
| UI / themes / updates | TT branding, 2 existing widgets, light/dark, RU/EN | Quick settings tile, per-app icons, better diagnostics, accessible layout, signed update mechanism; preserve approved logo and widgets. |
| Platforms | Android beta; others not production verified | Desktop and Apple signing, TV input/transfer protocol with short-lived pairing codes. |
| Service platform | Separate staged backend/account work | Auth, revocation, payments, provider terms, security review. |

Do not activate insecure TLS, global routing bypass, background credential fetch or hardware identifier transmission by default. Keep main and client-appearance untouched during audit. Source CI only on happ-feature-parity; APK build remains explicit after review. No claims of actual runtime compatibility until device acceptance.
