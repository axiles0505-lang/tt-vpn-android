# Telegram capabilities review — 2026-12-06

## Source distinction
The Blockchain Life presentation on 2026-12-02 announced expanded developer infrastructure, Newsfeed, AI interfaces and translation. The official Serverless documentation already lists Mini App hosting as of 2026-10-06. Announcements do not establish production access, quotas, pricing, SLA or eligibility for TT VPN.

## Integration strategy
- Keep the independent HTTPS account, payment and entitlement backend as authoritative. Neither Telegram identity nor reachability is required for VPN renewal, payment reconciliation or account recovery.
- Evaluate Telegram Serverless as an optional presentation/notification adapter: lightweight JS modules, Mini App hosting, minimal non-authoritative SQLite data and outbound HTTPS to our restricted API. No automatic migration of existing Remnashop Python/container services into the restricted V8 runtime.
- Use the existing Remnashop integration as the baseline. Compare cost, availability, portability and security of a thin Serverless adapter against separately hosted bot before choosing.
- Validate Mini App identity on the backend, link to independently authenticated accounts with short-lived single-use credentials, use scoped server credentials and avoid logging secrets. Never put VPN private keys or merchant secrets in Telegram's front end.
- Stars for digital purchases inside Telegram; standalone website for SBP subject to merchant approval, platform rules and applicable law.
- Optional support assistant: public FAQ and sanitized user-submitted diagnostics only. No chat-history ingestion, raw configurations or autonomous changes to billing or access permissions. Require explicit user confirmation for sensitive actions.
- Guest mode only for generic FAQ; no account or payment data in public chats. Bot-to-bot communication optional, disabled by default; rate-limit and deduplicate, prevent reply loops.
- International support and public channel content may benefit from translation and Newsfeed. Do not rely on Premium-only or unreleased functions. Marketing subject to applicable rules.
- No blockchain/staking integration in initial launch; it does not solve independent SBP renewal.

## Acceptance checks
1. Confirm BotFather access, Serverless pricing/limits and service terms with a test bot; no live customer data.
2. Check authenticated server-to-server calls, secret handling, timeout/error recovery and identity validation.
3. Disable Telegram completely in tests: direct website renewal, account recovery and VPN entitlement sync must continue independently.
4. Verify platform policy compliance, merchant approval and independent hosting reachability before accepting payments.

Official references:
https://core.telegram.org/bots/serverless/
https://core.telegram.org/bots/features
https://core.telegram.org/bots/api-changelog
https://core.telegram.org/bots/payments-stars

Presentation reporting:
https://forklog.com/news/telegram-predstavil-masshtabnye-obnovleniya-dlya-messendzhera

Status: design decision only. No bot registration, cloud deployment, live integration or confirmed cost savings.
