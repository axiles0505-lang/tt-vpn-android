# TT VPN — subscriptions and billing

## Product requirements (2026-12-06)
- Telegram bot for account linking, subscription status, renewal reminders, device management and support.
- Independent web account and checkout with Russian ruble payments via SBP, subject to merchant eligibility, applicable law and provider approval.
- Digital purchases inside Telegram bots/mini apps must use Telegram Stars (XTR); do not implement third-party digital checkout inside Telegram. Review applicable Telegram and app-store rules before launch.
- Android app should receive account entitlements through authenticated HTTPS API; no manual configuration for normal users. Use single-use short-lived account linking tokens, not payment credentials or permanent VPN secrets in URLs.

## Proposed backend
- PostgreSQL records: accounts, verified Telegram links, plans, subscriptions, devices, orders, payment events, gateway entitlements, audit log.
- Payment provider adapter; YooKassa is a candidate for SBP, not selected or approved. Confirm merchant eligibility and permitted business category before live integration.
- Confirm payment status server-side with provider API and reconcile order ID, amount and currency. Handle duplicate or delayed notifications idempotently; never activate from a client redirect or screenshot alone.
- Renewals extend active entitlements; expiry and cancellation revoke access in accordance with terms. No automatic renewal without explicit authorization. Support refunds, receipts and reconciliation as required.
- Android app syncs entitlement expiry and available device count without exposing billing secrets. Telegram bot can notify about successful payments and upcoming expiration. Offer an independent account recovery path.
- Admin console: role-based access, MFA, audit logs, payment reconciliation, subscription/device administration. Minimize personal data and avoid collecting browsing logs.

## Rollout
1. Mock billing and entitlement state machine in a test environment.
2. Test account linking and Telegram notification bot.
3. Obtain commercial hosting and payment provider approval, review jurisdiction and distribution rules, then integrate payment sandbox.
4. Test replay, failed payments, expiry, refunds and recovery before accepting money.

References: https://core.telegram.org/bots/payments-stars ; https://yookassa.ru/developers/payment-acceptance/integration-scenarios/manual-integration/other/sbp ; https://yookassa.ru/developers/using-api/webhooks

Status: design only. No live bot, merchant account, payment acceptance or pricing approved.
