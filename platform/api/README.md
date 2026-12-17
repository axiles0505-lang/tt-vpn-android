# TT VPN shared API contract — development v1

The initial executable contract lives in ../billing/subscription_api.py. All clients (Flutter, independent web cabinet, optional Telegram adapter) must use authenticated HTTPS in production. VPN entitlement does not gate access to account or payment endpoints.

GET /v1/me/subscription
Authorization: Bearer <independent account session>
Response: schema_version (1), state (none / expired / pending_activation / active), expires_at (UTC ISO 8601 or null), server_time (UTC ISO 8601), can_renew (boolean).
401 for missing/invalid session; 405 for unsupported method. Account is determined by trusted session resolver, never a request-supplied account ID. Cache-Control: no-store. Payment success is distinct from gateway activation.

This read-only prototype runs with injected session validation and an in-memory ledger in tests. No production tokens, public endpoint, account registration, hosted checkout or provider credentials. Active state requires a future verified gateway provisioning workflow; never set active merely because a payment callback was received.

Future endpoints: independent sign-in/recovery, device enrollment and revocation, checkout creation, order status and authenticated profile delivery. Remnawave/Remnashop integration must use one authoritative account and entitlement record, not duplicate balances. Telegram adapter must not hold merchant or gateway administrative secrets. All state-changing endpoints require authorization, replay protection, rate limits and audit. Merchant approval and direct network reachability remain release gates.

## Isolated storefront extension

The initial subscription endpoint above remains read-only. See [the trial contract](../billing/SHOP.md) for authenticated orders, channel selection, synthetic profiles and the separate local-only session fixture. The bearer-protected test feed checks the response format and is not a public subscription link.
