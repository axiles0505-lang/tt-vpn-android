"""Durable subscription activation for a single SQLite host.

The caller supplies a trusted panel reader. No job ever writes to a remote
service, stores the response, or takes a gateway identity from the client.
Only a matching, unexpired lease may acknowledge the latest paid revision.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
import re
import secrets
from time import monotonic_ns

from remnawave_adapter import GatewayBinding, GatewayMismatch, confirm_panel_entitlement
from sqlite_ledger import utc, write_one


_LEASE = timedelta(seconds=90)


class _StaleClaim(ValueError):
    """The worker has lost authority to write any disposition."""


def _locked_time(now):
    # The worker passes its clock so time spent waiting for BEGIN IMMEDIATE
    # counts against both deadlines. Explicit timestamps remain supported
    # for direct callers replaying a fixed instant.
    return utc(now() if callable(now) else now)


def _lease_digest(token):
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{48}", token):
        raise ValueError("Invalid activation claim")
    return sha256(token.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Claim:
    binding: GatewayBinding
    revision: int
    expires_at: datetime
    token: str = field(repr=False)
    started_at: datetime
    started_ns: int = field(repr=False)


class ActivationQueue:
    def __init__(self, ledger):
        self.ledger = ledger
        with ledger.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS gateway_bindings (
                account TEXT PRIMARY KEY NOT NULL,
                panel_id INTEGER NOT NULL UNIQUE,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE)""")
            db.execute("""CREATE TABLE IF NOT EXISTS activation_claims (
                account TEXT PRIMARY KEY REFERENCES outbox(account) ON DELETE CASCADE,
                revision INTEGER NOT NULL, token TEXT NOT NULL,
                retry_at TEXT NOT NULL, attempts INTEGER NOT NULL,
                blocked INTEGER NOT NULL DEFAULT 0)""")
            # Older workers stored the original 48-character lease. Preserve
            # the deadline and attempt count without retaining the bearer value.
            legacy = db.execute("""SELECT account,token FROM activation_claims
                                  WHERE length(token)=48""").fetchall()
            if legacy:
                db.execute("PRAGMA secure_delete=ON")
            for account, token in legacy:
                write_one(db, "UPDATE activation_claims SET token=? WHERE account=?",
                          (_lease_digest(token), account))

    def bind(self, binding):
        """Trusted server setup only. Never silently reassign an identity."""
        if (type(binding.user_id) is not int or not 1 <= binding.user_id < 2**63 or
                not isinstance(binding.account_id, str) or not binding.account_id.strip() or
                not isinstance(binding.username, str) or
                not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", binding.username)):
            raise ValueError("Invalid gateway binding")
        expected = (binding.user_id, binding.username)
        with self.ledger.transaction() as db:
            db.execute("INSERT OR IGNORE INTO gateway_bindings VALUES (?,?,?)",
                       (binding.account_id, *expected))
            current = db.execute("SELECT panel_id, username FROM gateway_bindings WHERE account=?",
                                 (binding.account_id,)).fetchone()
            if current != expected:
                raise ValueError("Gateway identity already in use")

    def claim(self, now):
        with self.ledger.transaction() as db:
            started_ns = monotonic_ns()
            now = _locked_time(now)
            row = db.execute("""
                SELECT o.account, o.revision, o.expiry, b.panel_id, b.username,
                       CASE WHEN c.revision=o.revision THEN c.attempts ELSE 0 END
                FROM outbox o JOIN gateway_bindings b ON b.account=o.account
                JOIN accounts a ON a.id=o.account AND a.revision=o.revision AND a.pending=1
                LEFT JOIN activation_claims c ON c.account=o.account
                WHERE o.expiry>? AND (c.account IS NULL OR c.revision<>o.revision
                       OR (c.blocked=0 AND c.retry_at<=?))
                ORDER BY o.expiry, o.account LIMIT 1
            """, (now.isoformat(), now.isoformat())).fetchone()
            if row is None:
                return None
            account, revision, expiry, user, name, attempts = row
            token = secrets.token_hex(24)
            lease_end = (now + _LEASE).isoformat()
            write_one(db, """INSERT INTO activation_claims VALUES (?,?,?,?,?,0)
                       ON CONFLICT(account) DO UPDATE SET revision=excluded.revision,
                       token=excluded.token, retry_at=excluded.retry_at,
                       attempts=excluded.attempts, blocked=0""",
                      (account, revision, _lease_digest(token), lease_end, attempts + 1))
            return Claim(GatewayBinding(account, user, name), revision,
                         datetime.fromisoformat(expiry), token, now, started_ns)

    @staticmethod
    def _active(db, claim, now):
        # UTC coordinates workers after restart. An in-process observation
        # must also fit within both budgets measured from the locked claim.
        # Never persist a monotonic timestamp or use it to reclaim a job.
        elapsed = timedelta(microseconds=(monotonic_ns() - claim.started_ns) // 1000)
        budget = min(_LEASE, claim.expires_at - claim.started_at)
        if now < claim.started_at or not timedelta() <= elapsed < budget:
            raise _StaleClaim("Activation claim is stale")
        row = db.execute("""SELECT c.attempts FROM activation_claims c
            JOIN outbox o ON c.account=o.account AND o.revision=c.revision
            JOIN gateway_bindings b ON b.account=c.account
            WHERE c.account=? AND c.revision=? AND c.token<>'' AND c.token=? AND c.retry_at>?
            AND c.blocked=0 AND o.expiry=? AND o.expiry>?
            AND b.panel_id=? AND b.username=? COLLATE BINARY""",
            (claim.binding.account_id, claim.revision, _lease_digest(claim.token), now.isoformat(),
             claim.expires_at.isoformat(), now.isoformat(),
             claim.binding.user_id, claim.binding.username)).fetchone()
        if not row:
            raise _StaleClaim("Activation claim is stale")
        return row[0]

    def defer(self, claim, now, *, review=False):
        """End a lease and report the disposition written in the transaction."""
        with self.ledger.transaction() as db:
            now = _locked_time(now)
            attempts = self._active(db, claim, now)
            blocked = review or attempts >= 8
            seconds = min(3600, 15 * (2 ** min(8, attempts - 1)))
            write_one(db, """UPDATE activation_claims SET retry_at=?, token='', blocked=?
                       WHERE account=?""",
                      ((now + timedelta(seconds=seconds)).isoformat(), int(blocked),
                       claim.binding.account_id))
        return "review" if blocked else "deferred"

    def resume_reviewed(self, account, revision):
        """Requeue only the specified quarantined revision after operator review."""
        # SQLite applies column affinity to comparison parameters. Do not
        # accept strings, floats or booleans as a specific reviewed revision.
        if (not isinstance(account, str) or not account.strip() or
                type(revision) is not int or not 1 <= revision < 2**63):
            return False
        with self.ledger.transaction() as db:
            cursor = db.execute("""DELETE FROM activation_claims WHERE account=?
                       AND revision=? AND blocked=1 AND EXISTS (
                       SELECT 1 FROM outbox o WHERE o.account=activation_claims.account
                       AND o.revision=activation_claims.revision)""", (account, revision))
            return cursor.rowcount == 1

    def _confirm(self, claim, account, revision, expiry, now):
        with self.ledger.transaction() as db:
            now = _locked_time(now)
            self._active(db, claim, now)
            if (claim.binding.account_id != account or claim.revision != revision or
                    claim.expires_at != utc(expiry)):
                raise GatewayMismatch("Unexpected account or expiry")
            return self.ledger._confirm_locked(db, account, revision, claim.expires_at)

    def verify_next(self, get_json, clock):
        """Call the read-only adapter outside the database lock. Workers must
        supply a bounded transport. Never persist raw exceptions or tokens.
        """
        claim = self.claim(clock)
        if claim is None:
            return "idle"
        queue = self

        class LeasedLedger:
            def account_state(self, account_id):
                with queue.ledger.transaction() as db:
                    queue._active(db, claim, utc(clock()))
                    return queue.ledger._state(db, account_id)

            def confirm_gateway_activation(self, account_id, revision, observed_expiry, now):
                return queue._confirm(claim, account_id, revision, observed_expiry, clock)

        try:
            confirm_panel_entitlement(LeasedLedger(), claim.binding, claim.revision,
                                      claim.started_at, get_json)
            return "confirmed"
        except _StaleClaim:
            # A second clock reading must not turn a rejected reply into a hold.
            return "superseded"
        except (ValueError, OSError) as exc:
            try:
                return self.defer(claim, clock, review=isinstance(exc, ValueError))
            except ValueError:
                return "superseded"
