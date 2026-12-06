# Development persistence

SQLiteLedger is a file-backed alternative to RenewalLedger. Verified payment,
entitlement revision and outbox job are committed in one database transaction.
A repeated payment ID cannot extend the plan twice. A newer renewal replaces the
pending job; stale confirmation cannot clear it. Tests cover restart and rollback.

This is not yet a deployed billing system. The demo remains in-memory.
Next: trusted provider verification, production database migrations and backups,
per-account serialized worker with leases, durable gateway bindings, refund
reconciliation and staging validation. For Remnawave v3, the update contract is
PATCH /api/users with numeric id and expireAt (absolute expiry, not a relative
extension); confirm via read-back before clearing the job. See:
https://pkg.go.dev/github.com/rwx-core/remnawave-api-go/v3@v3.4.11/api
https://f.docs.rw/t/topic/354

No live panel writes or payment acceptance. SQLite implementation assumes a local
development filesystem; a production deployment needs access restrictions,
retention/backup testing and an independently reviewed multi-worker design.
