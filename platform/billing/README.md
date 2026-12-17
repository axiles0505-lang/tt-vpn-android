# TT VPN Pay: isolated renewal tests

This is a test-only entitlement model. It has no network dependency, no Telegram dependency, no credentials, no payment provider integration, and no customer-facing endpoint. Prices in tests are fictitious.

Run from platform/billing: python3 -m unittest -v

The model checks order identity, amount/currency, confirmed payment status, duplicate payment IDs and order replays. A paid order remains pending provisioning; it does not prove a working VPN. An active plan extends from the previous expiry; an expired plan extends from current server time.

Production requires authenticated provider status verification, persistent ACID transactions with unique constraints, durable provisioning outbox, refunds/reconciliation, identity verification and account recovery, a hosted HTTPS checkout and direct network reachability testing. The in-memory model must not be used to accept real money.

## Web and Telegram subscription rehearsal

See [SHOP.md](SHOP.md) for the separate SQLite trial, browser and Mini App views, offline export, Bot API fixtures and Android format test. These are isolated simulations. Existing renewal and read-only cabinet tests still work without those entry points.
