# TT VPN Pay: isolated renewal tests

This is a test-only entitlement model. It has no network dependency, no Telegram dependency, no credentials, no payment provider integration, and no customer-facing endpoint. Prices in tests are fictitious.

Run from platform/billing: python3 -m unittest -v

The model checks order identity, amount/currency, confirmed payment status, duplicate payment IDs and order replays. A paid order remains pending provisioning; it does not prove a working VPN. An active plan extends from the previous expiry; an expired plan extends from current server time.

Production requires authenticated provider status verification, persistent ACID transactions with unique constraints, durable provisioning outbox, refunds/reconciliation, identity verification and account recovery, a hosted HTTPS checkout and direct network reachability testing. The in-memory model must not be used to accept real money.

## Web and Telegram subscription rehearsal

See [SHOP.md](SHOP.md) for the separate SQLite trial, browser and Mini App views, offline export, Bot API fixtures and Android format test. These are isolated simulations. Existing renewal and read-only cabinet tests still work without those entry points.

### Offline settlement rehearsal (no merchant calls)

On a **trusted, quiescent synthetic snapshot** and independently prepared complete test event lists for both storefronts at the **same cutoff**, run:

    python3 -B statement_check.py --snapshot /path/to/trial.db --statement /path/to/synthetic.json

The JSON contains `format: "tt-vpn-synthetic-statement-v1"`, `complete_channels: ["web","mini"]` and an `events` array. Each event supplies `channel`, `kind` (confirmed `charge` or full `refund`), raw `charge_id`, TT checkout `order`, positive integer `amount_minor` and `currency` (web RUB kopecks, mini whole XTR). List a settled payment and its full reversal separately. Do not supply partial/export pages, live credentials, bank statements or customer records. This tool cannot verify completeness of its input; partial refunds, fees and payouts are outside this model.

Exit 0: events agree; 1: missing, unexpected or mismatched events; 2: invalid input/snapshot. Counts remain separate by channel, and suspect statement rows are numbered from 1. A recorded hold counts as evidence of receipt, **not** of credited entitlement or a resolved refund. Existing manual reviews are counted separately even when the streams match. No external API, balance correction, access grant, refund or database write is performed.
