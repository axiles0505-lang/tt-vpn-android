# Remnawave v3 integration preview

Read-back adapter validates a server-owned account binding, numeric panel user ID,
username, ACTIVE status and exact expiry before confirming the current revision.
The API contract is based on the v3.4.11 generated API reference:
https://pkg.go.dev/github.com/rwx-core/remnawave-api-go/v3@v3.4.11/api
Version changes: https://f.docs.rw/t/topic/354

No live panel is contacted, no credentials stored and no user is created or
updated by this code. Tests inject synthetic API responses. The installed panel
version, precise API contract, clock/expiration precision, scoped token support
and active node assignment must be checked in staging. Panel ACTIVE is not proof
of actual VPN traffic. Production requires durable account bindings, serialized
per-account provisioning, retry/outbox, reconciliation and verified node access.
Never reuse the personal ProfitServer VPS for third-party service without approval.
