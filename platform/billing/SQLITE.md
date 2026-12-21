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

## Release candidate checks

Run these commands from platform/billing. They use synthetic accounts only.

    python3 -m unittest
    python3 staging_check.py

The second check creates an isolated database, runs the read-only WSGI API on
an ephemeral loopback port and verifies session, payment replay, activation,
revocation and expiry. It deletes its temporary database on exit.

Run `python3 -B -m unittest -v test_crash_recovery` to isolate the process
failure checks. A disposable child exits without cleanup either just before
SQLite commits or just after commit, before acknowledgement. The tests cover
both storefronts, with synthetic renewal events and a simulated gateway read.
They reopen the original database and an independent restored copy, check the
90-second lease boundary, and replay the same event again at checkout expiry.
Neither a host power loss nor failures of real payment providers are simulated.

ActivationQueue stores unique bindings and uses a 90-second exclusive claim
per paid revision. It stores a digest of the random lease credential and
converts older in-flight rows on startup without extending the lease.
A crash allows a later read after the lease expires. During each attempt
the worker checks UTC and locally elapsed monotonic time after acquiring
the SQLite lock. A reply received before the claim's UTC start or outside
either the lease or the remaining paid term returns `superseded`. It cannot
confirm activation, change the retry delay or put the revision on hold.
Monotonic readings stay in memory. Reclaim after restart still requires UTC
to reach the persisted deadline, even when the previous clock was frozen.
A transport failure during a valid lease releases it. The first seven failures return
`deferred` with delays of 15, 30, 60, 120, 240, 480 and 960 seconds.
From attempt eight, a transport failure returns `review` and puts the
revision on hold. An identity mismatch also requires review immediately.
Only the exact account and integer revision can lift that hold. A newer renewal
invalidates stale responses. No remote write occurs. Keep panel read timeouts
shorter than the lease. Production needs its own identity-bound write path,
rate limits, audited reconciliation, health checks and disaster recovery.

DeviceSessions stores digests of random 15-minute bearer sessions. A trusted
identity service must issue them. Its policy caps concurrent sessions and is
separate from any limit or revocation at the VPN gateway. The synthetic
sign-in in staging_check.py is never a public endpoint.

The ledger checks each required row change before committing a receipt,
a renewal or an activation. The account and its pending job must match by
identity, revision and expiry. A skipped database change rolls back the
transaction, including when a trigger ignores the write without raising.
The same rule applies to issuing a replacement session or recovery challenge.

## Recovery rehearsal

Run `python3 -m unittest -v test_staging_restore` on synthetic data only.
The rehearsal copies the last committed SQLite state into a private temporary
directory. It checks integrity, foreign keys, receipt totals, revision counts
and pending activations before opening the copy. Copied sessions and in-flight
leases are invalidated. Before exposing the copy, the rehearsal checks that
no session, delegated feed access, recovery challenge or worker lease remains
and rechecks the subscription records. Pending work requires a fresh read-back. Transport
backoff and manual review remain in force. The source is opened read-only.

The rehearsal checks activation bindings, retry timestamps and counters,
device ownership and the order of revocation requests and confirmations.
A newer paid term may supersede an earlier activation claim. Old device
queues without a lease table can still be processed. Every cleanup statement
must account for its own writes, including the expected foreign key cascades.
Unexpected changes to a review hold, pending revocation or retry record
abort recovery even if the remaining rows still satisfy foreign keys.

This test has no restore-in-place command. It does not reconcile events after
the snapshot, provide encrypted long-term storage or authorize a deployment.

For ledgers with a storefront, also run `python3 -B -m unittest test_receipt_review`.
Recovery compares orders and receipts with the recorded owner, term, currency,
subscription revision, Stars approval and reconciliation records. Both store
tables must be present together. A historical price remains valid if the
receipt and order agree. Only external reconciliation could establish whether
the original receipt itself was genuine.
