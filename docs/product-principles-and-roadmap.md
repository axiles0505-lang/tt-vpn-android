# TT VPN product principles and feature roadmap

TT VPN should learn from established VPN products without copying proprietary code, branding, or undocumented implementation details. We will implement features only when they are technically verified, legally appropriate, and supportable within the project budget.

## Product principles

1. **Privacy by design**
   - Collect the minimum account and diagnostic data needed to operate the service.
   - Do not log browsing destinations, DNS history, or traffic contents.
   - Publish a clear privacy policy before public launch; never claim "no logs" until backend behavior has been independently reviewed.
   - Keep credentials and WireGuard private keys out of source control, crash reports, and ordinary logs.

2. **Trust and transparency**
   - Keep the Android client source reviewable.
   - Document the VPN protocol, data flows, permissions, and known limitations.
   - Plan independent security review before a broad public release.
   - Show honest connection state: connected only after the tunnel backend confirms it.

3. **Reliable core connection**
   - Use the established WireGuard implementation already integrated.
   - Add Android VPN consent, reconnect handling, and clear failure states.
   - Add DNS and IPv6 leak testing before claiming full leak protection.
   - Evaluate Android Always-on VPN and lockdown compatibility; expose user-facing guidance only after lifecycle behavior is tested.

4. **Simple user experience**
   - One-tap Quick Connect to the best healthy server.
   - Clear server list with country, latency, load, and availability when measured.
   - Visible connection duration and current location.
   - Accessible, lightweight interface that works well on Android phones.

5. **Useful privacy controls**
   - DNS filtering for ads, trackers, and malicious domains, with transparent lists and an easy off switch.
   - Per-app split tunneling on Android.
   - Optional kill-switch guidance using Android's supported Always-on / lockdown settings, after compatibility testing.
   - Multi-hop only as a later premium feature after the single-hop network is stable.

6. **Performance and reliability**
   - Measure latency, throughput, packet loss, reconnect time, and battery use.
   - Prefer nearby healthy servers rather than promising arbitrary speed.
   - Test Wi-Fi/mobile handoff and background operation.
   - Do not advertise unlimited speed, global coverage, or streaming support without evidence.

7. **Fair free and premium plans**
   - Free tier should be useful and safe, with transparent server and capacity limits.
   - Premium may add more locations, higher capacity, multi-hop, and advanced controls.
   - No deceptive countdowns, hidden renewals, or sale of browsing data.
   - Pricing and limits must reflect actual server costs.

## Feature inspiration map

| Established product pattern | TT VPN direction |
| --- | --- |
| Proton VPN: open-source clients, independent audits, DNS filtering, split tunneling, Secure Core | Reviewable client, audit plan, DNS filtering, split tunneling; multi-hop later |
| Mullvad: minimal account data, no-activity-logging policy, kill switch, WireGuard options | Minimal account model, strict data minimization, tested traffic blocking and protocol reliability |
| NordVPN: quick connect, threat protection, specialty routes | Quick Connect, carefully scoped DNS threat filtering, specialty routes only after core reliability |
| ExpressVPN: RAM-only server approach, streamlined protocol, consistent infrastructure | Minimize persistent server data; consider RAM-only infrastructure when budget and operations permit |

These are product inspirations, not claims that TT VPN already implements equivalent protections.

## Delivery order

### Phase 1 — working foundation
- [x] Android app skeleton and branded interface
- [x] WireGuard tunnel dependency and controller adapter
- [x] Backend profile-provider interface placeholder
- [x] Successful reproducible debug APK build (verified by GitHub Actions)
- [x] Backend API v1 security and profile-delivery design draft
- [x] Netherlands first-gateway deployment checklist
- [ ] Select VPS provider and provision one real test server
- [ ] Securely issue a single-device test profile
- [ ] VPN consent and real connect/disconnect state

### Phase 2 — trust and safety
- [ ] DNS and IPv6 leak tests
- [ ] Reconnect and network-switch tests
- [ ] Android Always-on / lockdown compatibility tests
- [ ] Privacy policy and data-retention design
- [ ] External security review

### Phase 3 — product features
- [ ] Quick Connect and server health/latency display
- [ ] Split tunneling
- [ ] DNS filtering
- [ ] Free and Premium entitlements
- [ ] Multi-hop after single-hop operations are reliable

## Non-negotiable release criteria

TT VPN must not claim to be connected unless the tunnel is actually established. It must not claim no-logs, leak protection, kill-switch protection, audited security, global coverage, or high speed until each claim is supported by implementation and test evidence.
