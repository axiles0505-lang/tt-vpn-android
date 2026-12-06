# TT VPN Pay — independent renewal and recovery

Mandatory launch requirement: a customer with an expired subscription must be able to renew without Telegram, an active VPN, or another device running VPN.

## Architecture
- Separate public HTTPS web account and billing API from VPN gateways and Telegram. Choose hosting and payment providers approved for the service and reachable directly from target networks; verify availability, privacy and applicable law. No assumption of permanent reachability.
- Independent account ID, verified email and password/passkey or email recovery; Telegram linking optional. Never require Telegram authentication for account recovery or renewal. Rate limit recovery, use short-lived one-time tokens, avoid account enumeration.
- Store only necessary account and entitlement data. Keep signing keys, merchant credentials and VPN secrets server-side or in appropriate secure storage, never in URLs or source control.
- On expiry, keep account, checkout eligibility, support and subscription sync usable. Stop the expired paid tunnel and avoid a dead-end UI. Never silently disable a user's OS-level kill switch or always-on lockdown. Explain when OS policy prevents direct connections and provide explicit user-controlled recovery steps or another device's browser.
- Provide independent website, bookmarked account URL, email reminders and payment link; optional SMS with consent and verified contact, subject to delivery and privacy checks.
- SBP payment through approved merchant gateway's hosted checkout: bank-app button on mobile, dynamic QR on desktop. Card payment fallback. Optional recurring payment only with explicit authorization and accessible cancellation. No real payment acceptance until merchant approval.
- Payment provider notifications are not sufficient alone: retrieve trusted payment status, verify merchant/order/amount/currency, apply each success atomically and idempotently; keep refunds and chargeback reconciliation. Never activate on return URL or screenshot.
- Reconcile paid entitlement with gateway access, retry failed provisioning idempotently, distinguish paid/pending activation from active. Client checks status after returning from checkout. No requirement to reinstall app or manually reimport keys.
- Telegram is an optional channel; digital purchases inside Telegram use Stars. Web checkout is independent. For app-store builds, payment UI and external-link behavior must comply with storefront and regional policies; do not assume SBP can be linked inside every app.
- A limited billing-only tunnel or grace period is optional future resilience, not the primary solution. No general traffic after expiry; any future restricted channel must be narrowly authorized and independently tested for open-proxy risk. It cannot solve an unreachable gateway.

## Required acceptance tests
1. Expired account; Telegram unavailable; VPN off; direct browser access; sign in using email/passkey and complete sandbox SBP.
2. Same-device bank app opens and returns; desktop QR paid from phone without VPN.
3. Duplicate notifications, mismatched amount/currency, failed or delayed payment, refund and provisioning outage.
4. App restart and fresh installation; recovery without Telegram; subscription sync across Android, Windows, Linux, iOS and macOS.
5. OS lockdown/kill switch enabled: no unexpected direct traffic; clear explanation and explicit recovery path.
6. Test DNS/TLS and checkout from representative target-country Wi-Fi and mobile operators, including expired account. Test billing and VPN outages independently.
7. App store policy review, merchant approval, cancellation, privacy and receipts before release.

References: https://yookassa.ru/developers/payment-acceptance/integration-scenarios/manual-integration/other/sbp
https://yookassa.ru/developers/using-api/webhooks
https://core.telegram.org/bots/payments-stars
https://developer.apple.com/app-store/review/guidelines/
https://support.google.com/googleplay/android-developer/answer/9858738

Status: product requirement only; no deployed checkout, real payment or verified reachability. Hosting and merchant choice remain open.
