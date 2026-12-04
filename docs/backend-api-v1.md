# TT VPN backend API v1 — design draft

Status: design only. No production endpoint exists yet.

## Goals

- Provision one test WireGuard gateway first.
- Keep each device's WireGuard private key on that device.
- Deliver only the configuration data the client needs over authenticated HTTPS.
- Never put credentials, private keys, live profiles, or server secrets in Git.
- Do not report a connected state until the Android WireGuard backend confirms `UP`.

## Trust boundaries

1. Android app: generates and stores its WireGuard private key using Android Keystore-backed protection where practical.
2. API: authenticates the user/device, validates the submitted public key, and provisions/revokes the corresponding peer.
3. Gateway: holds server-side WireGuard configuration and routes client traffic.
4. Admin environment: stores gateway and deployment credentials outside the repository.

The API must never receive or store the device private key.

## Proposed endpoints

All endpoints require HTTPS. Authenticated endpoints require a short-lived access token.

### POST /v1/devices

Register a device public key.

Request:
```json
{
  "device_name": "Samsung Android",
  "wireguard_public_key": "<base64-public-key>"
}
```

Response:
```json
{
  "device_id": "opaque-device-id",
  "status": "pending"
}
```

Rules:
- Accept only a valid WireGuard public key.
- Apply per-account and per-IP rate limits.
- Do not accept private keys.
- Avoid collecting unnecessary device identifiers.

### GET /v1/devices/{device_id}/profile

Return the peer parameters needed to assemble a local WireGuard profile.

Response:
```json
{
  "device_id": "opaque-device-id",
  "interface": {
    "address": ["10.70.0.2/32"],
    "dns": ["<gateway-managed-dns-ip>"]
  },
  "peer": {
    "public_key": "<gateway-public-key>",
    "endpoint": "<gateway-hostname>:<wireguard-port>",
    "allowed_ips": ["0.0.0.0/0", "::/0"],
    "persistent_keepalive": 25
  },
  "expires_at": "<ISO-8601 timestamp>"
}
```

The values above are schema examples, not live server settings. The backend must allocate a unique address and return actual provisioned values. The Android app combines these values with its locally held private key in memory only.

### DELETE /v1/devices/{device_id}

Revoke the device peer. The API must be idempotent and return a clear result.

### GET /v1/servers

Return only public server metadata needed by the app: stable server ID, country/region, display name, and health status. Do not expose management addresses or internal infrastructure details.

## Security requirements

- TLS with normal certificate validation; never disable hostname or certificate checks.
- Short-lived access tokens, refresh/revocation strategy, and server-side authorization checks.
- Rate limits on authentication, registration, and profile retrieval.
- Validate all keys, device ownership, address allocation, and response fields.
- Never log authorization headers, private keys, full WireGuard profiles, or browsing/DNS activity.
- Keep gateway management access separate from the public API.
- Restrict firewall exposure to required services only.
- Rotate credentials and document incident response.
- Provide account/device revocation and abuse controls.
- Publish accurate privacy disclosures before public release.

## Android client behavior

1. Obtain explicit Android VPN consent.
2. Generate or load the device keypair locally.
3. Register only the public key with the API.
4. Fetch the authorized peer parameters.
5. Assemble the WireGuard configuration in memory; do not log it or write it to plaintext storage.
6. Start the official WireGuard backend on a background dispatcher.
7. Display Connected only after the backend reports `UP`.
8. On disconnect or revocation, stop the tunnel and clear temporary profile material from memory as far as practical.
9. Handle expired sessions, missing profiles, network loss, and server failure without claiming protection.

## First-server acceptance tests

- A device can register a public key and receive a unique tunnel address.
- A second device cannot retrieve the first device's profile.
- Revocation prevents future profile retrieval and disables the peer at the gateway.
- The Android tunnel reaches the gateway and routes intended traffic.
- DNS behavior is verified.
- IPv4 and IPv6 routing/leak behavior is tested; do not claim leak protection before passing.
- Wi-Fi/mobile handoff and reconnect behavior are tested.
- Disconnect reliably stops the tunnel.
- Logs and crash reports contain no secrets or browsing activity.

## Not in scope for v1

- Multi-hop, multiple countries, streaming guarantees, ad blocking, Premium billing, or claims of no-logs.
- Automated production deployment before the first gateway has been manually reviewed and tested.

## Decisions required before implementation

- **First gateway region: Netherlands (selected for the initial test).**
- Hosting provider and exact data-center region within the Netherlands.
- API hosting location and domain.
- Account/authentication model.
- Gateway operating system and operational owner.
- Whether the first test is private/internal or public beta.

Do not paste server passwords, API tokens, private keys, or recovery codes into chat or commit them to this repository.
