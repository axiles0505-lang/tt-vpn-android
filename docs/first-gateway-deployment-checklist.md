# First Netherlands gateway — deployment checklist

Status: preparation only. No VPS has been purchased or configured.

## Scope of the first test

- One WireGuard gateway in the Netherlands.
- Private/internal test only; do not invite public users yet.
- Use one manually provisioned test device first.
- Keep the Android device private key on the device.
- Do not build a public account system, Premium billing, multi-region network, or automated provisioning until the tunnel passes the acceptance tests.

## Proposed technical baseline

| Area | Initial choice | Status |
| --- | --- | --- |
| Region | Netherlands | Selected |
| VPS provider / data center | Compare provider terms, price, and Amsterdam availability | Pending |
| Operating system | Ubuntu Server 24.04 LTS | Proposed; verify image availability |
| Tunnel | Official WireGuard implementation | Selected |
| First client | One Android test device | Pending |
| API / domain | Not required for the first manually provisioned private test | Deferred |
| Public launch | Not in scope | Not approved |

## Before provisioning

- [ ] An adult account owner reviews the provider's acceptable-use policy, VPN/network terms, recurring price, taxes, and cancellation terms.
- [ ] Confirm the selected plan's data-transfer allowance, network speed, IPv4 availability, and Netherlands location.
- [ ] Confirm the total recurring cost before payment.
- [ ] Use SSH public-key authentication; do not share passwords or private keys in chat.
- [ ] Record who is responsible for updates, billing, abuse notices, and incident response.
- [ ] Keep provider credentials and SSH private keys outside this repository.

## Host security baseline

- [ ] Install current security updates.
- [ ] Create a non-root administrator with narrowly scoped sudo access.
- [ ] Confirm key-based SSH access before changing SSH authentication settings.
- [ ] Restrict the firewall to required management access, the WireGuard UDP listener, and HTTPS only if/when an API is deployed.
- [ ] Do not expose database ports, internal services, or management dashboards to the public internet.
- [ ] Enable security-update monitoring and a documented reboot/maintenance process.
- [ ] Avoid collecting browsing, destination, or DNS activity logs.
- [ ] Do not store client private keys or plaintext client profiles on the gateway.
- [ ] Keep a revocation procedure for the test peer.

## First tunnel validation

- [ ] Provision one unique test peer and a single-device profile.
- [ ] Import the profile only into the test Android app/device through a secure local process.
- [ ] Verify the Android VPN consent flow.
- [ ] Verify tunnel establishment and teardown.
- [ ] Verify traffic routing, DNS resolution, and IPv4 behavior.
- [ ] Verify IPv6 behavior; disable or route it deliberately until tested.
- [ ] Test Wi-Fi to mobile-data handoff and recovery after network loss.
- [ ] Measure baseline latency, throughput, packet loss, and reconnect time.
- [ ] Revoke the test peer and verify it can no longer connect.
- [ ] Inspect application and server logs for accidental secret exposure.

## Go / no-go gate

Do not connect public users or advertise privacy/security guarantees until every applicable test above passes and the privacy disclosures, support process, and operational ownership are ready.

A successful Android APK build is not evidence that a VPN server is deployed or that traffic is protected.
