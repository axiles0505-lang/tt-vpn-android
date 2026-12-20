"""Device-scoped revocation contract for the isolated TT VPN trial.

There is no network transport and no live panel adapter. A verified loss,
device replacement or retirement at the test node can enqueue a binding.
Confirmation requires observing that peer disabled with no active sessions.
"""
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
import re
import secrets
import sqlite3
from time import monotonic_ns

from sqlite_ledger import utc, write_one

_LEASE_SECONDS = 30


@dataclass(frozen=True)
class PeerBinding:
    account: str = field(repr=False)
    handle: str = field(repr=False)
    peer_id: str = field(repr=False)


@dataclass(frozen=True)
class PeerObservation:
    peer_id: str = field(repr=False)
    enabled: bool
    active_connections: int


class TrialPeerRevocations:
    def __init__(self, sessions):
        self.sessions = sessions
        with sessions.ledger.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS trial_peer_bindings (
                peer TEXT PRIMARY KEY NOT NULL,
                handle TEXT UNIQUE NOT NULL, account TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS trial_peer_revoke_outbox (
                peer TEXT PRIMARY KEY NOT NULL REFERENCES trial_peer_bindings(peer),
                requested TEXT NOT NULL, confirmed TEXT)""")
            # A separate table also handles queues created before leases existed.
            db.execute("""CREATE TABLE IF NOT EXISTS trial_peer_attempts (
                peer TEXT PRIMARY KEY REFERENCES trial_peer_revoke_outbox(peer) ON DELETE CASCADE,
                attempt INTEGER NOT NULL CHECK(attempt>0),
                available TEXT NOT NULL, leased INTEGER NOT NULL CHECK(leased IN (0,1)))""")

    def bind_for_trial(self, account, handle):
        """Generate a fresh immutable fixture identity for this installation."""
        with self.sessions.ledger.transaction() as db:
            now = utc(self.sessions.clock()).isoformat()
            if not db.execute("""SELECT 1 FROM sessions_v1
                    WHERE account=? AND handle=? AND expires>?""",
                    (account, handle, now)).fetchone():
                raise PermissionError("Unknown device")
            if db.execute("SELECT 1 FROM trial_peer_bindings WHERE handle=?",
                          (handle,)).fetchone():
                raise ValueError("This device already has a fixture peer")
            peer = "trial-" + secrets.token_urlsafe(24)
            write_one(db, "INSERT INTO trial_peer_bindings VALUES (?,?,?)",
                      (peer, handle, account))
            return PeerBinding(account, handle, peer)

    def admit_for_trial(self, keys, token):
        """Check each new login against the local key and the current ledger.

        A committed loss report blocks a new connection before the worker
        reaches the gateway. Confirmed rows also exclude stale local keys.
        No session is needed: the cabinet login can expire independently.
        """
        peer = keys.admit(token, int(utc(self.sessions.clock()).timestamp()))
        if not isinstance(peer, str) or not re.fullmatch(r"trial-[A-Za-z0-9_-]{32}", peer):
            return None
        uri = Path(self.sessions.ledger.path).absolute().as_uri() + "?mode=ro"
        checked_at = None

        def decision_time():
            nonlocal checked_at
            checked_at = utc(self.sessions.clock())
            return int(checked_at.timestamp())

        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
                # A ledger read can outlast the key. Conversely a loss report
                # can commit while the second key read waits. Compare versions
                # on this same connection and retry once without holding locks
                # across the two stores. Continuous change means no admission.
                for _ in range(2):
                    before = db.execute("PRAGMA data_version").fetchone()
                    row = db.execute("""SELECT a.expiry FROM trial_peer_bindings b
                        JOIN accounts a ON a.id=b.account
                        WHERE b.peer=? AND a.pending=0 AND NOT EXISTS (
                            SELECT 1 FROM trial_peer_revoke_outbox q WHERE q.peer=b.peer)""",
                        (peer,)).fetchone()
                    if not before or not row or not isinstance(row[0], str):
                        return None
                    expiry = utc(datetime.fromisoformat(row[0]))
                    if expiry.isoformat() != row[0]:
                        return None
                    checked_at = None
                    if keys.admit_current(token, decision_time) != peer:
                        return None
                    if checked_at is None or expiry <= checked_at:
                        return None
                    if db.execute("PRAGMA data_version").fetchone() == before:
                        return peer
        except (sqlite3.Error, ValueError, OverflowError):
            return None
        return None

    def queue_in_transaction(self, db, account, handle):
        # Keep the binding after session deletion; never reassign it to a new device.
        binding = db.execute("SELECT peer,account FROM trial_peer_bindings WHERE handle=?",
                             (handle,)).fetchone()
        if binding is None:
            return  # Account-only session, without a gateway profile.
        peer, owner = binding
        if owner != account:
            raise PermissionError("Recovery unavailable")
        return self._request(db, peer)

    def _request(self, db, peer):
        db.execute("""INSERT INTO trial_peer_revoke_outbox (peer,requested) VALUES (?,?)
                      ON CONFLICT(peer) DO NOTHING""",
                   (peer, utc(self.sessions.clock()).isoformat()))
        row = db.execute("SELECT confirmed FROM trial_peer_revoke_outbox WHERE peer=?",
                         (peer,)).fetchone()
        if row is None:
            raise RuntimeError("Device revocation was not recorded")
        return "pending" if row[0] is None else "confirmed"

    def sweep_expired_keys(self, keys):
        """One local poll. Do not sign the device out of its cabinet.

        Commit at the node first. A later sweep can repair a missed handoff
        even after clock correction. Match immutable bindings only and leave
        retries, in-flight leases and completed revocations untouched.
        """
        retired = keys.retire_due(int(utc(self.sessions.clock()).timestamp()))
        if not retired:
            return 0
        with self.sessions.ledger.transaction() as db:
            unqueued = db.execute("""SELECT b.peer FROM trial_peer_bindings b
                WHERE NOT EXISTS (SELECT 1 FROM trial_peer_revoke_outbox q
                                  WHERE q.peer=b.peer)""").fetchall()
            targets = [peer for peer, in unqueued if peer in retired]
            for peer in targets:
                self._request(db, peer)
            return len(targets)

    def revoke_for_verified_account(self, account, handle):
        """Internal loss report after independent owner and device verification.

        Only the immutable trial binding can authorize a target after the
        login is gone. Never mint a session or infer gateway success from
        the absence of an account session. No public request calls this.
        """
        if (not isinstance(account, str) or not account.strip()
                or not isinstance(handle, str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{24}", handle)):
            raise PermissionError("Unknown device")
        with self.sessions.ledger.transaction() as db:
            status = self.queue_in_transaction(db, account, handle)
            if status is None:
                raise PermissionError("Unknown device")
            # A login may have expired, been explicitly revoked, or been
            # removed by restore. A remaining one must have the same owner.
            row = db.execute("SELECT account FROM sessions_v1 WHERE handle=?", (handle,)).fetchone()
            if row:
                if row[0] != account:
                    raise PermissionError("Unknown device")
                write_one(db, "DELETE FROM sessions_v1 WHERE handle=? AND account=?",
                          (handle, account))
            return status

    def pending(self):
        with self.sessions.ledger.transaction() as db:
            rows = db.execute("""SELECT b.account,b.handle,b.peer
                FROM trial_peer_revoke_outbox q JOIN trial_peer_bindings b ON b.peer=q.peer
                WHERE q.confirmed IS NULL ORDER BY q.requested, q.peer""").fetchall()
        return [PeerBinding(*row) for row in rows]

    def process_next(self, disable_fixture, observe_fixture):
        """Claim one due peer. Callbacks run outside the write transaction.

        A timeout may leave a disabled peer pending. Disabling the same immutable
        fixture again must be safe. Never accept a reply from an expired attempt.
        """
        with self.sessions.ledger.transaction() as db:
            started_ns = monotonic_ns()
            started = utc(self.sessions.clock())
            # A clock correction must not postpone the first attempt.
            # Only an actual lease or retry delay can make a job unavailable.
            row = db.execute("""SELECT q.peer, COALESCE(a.attempt,0)+1, q.requested,
                    COALESCE(a.available,min(q.requested,?)) AS due
                FROM trial_peer_revoke_outbox q LEFT JOIN trial_peer_attempts a ON a.peer=q.peer
                WHERE q.confirmed IS NULL ORDER BY due,q.requested,q.peer LIMIT 1""",
                (started.isoformat(),)).fetchone()
            if row is None:
                return "idle"
            peer, attempt, requested, due = row
            if due > started.isoformat():
                return "pending"
            write_one(db, """INSERT INTO trial_peer_attempts VALUES (?,?,?,1)
                ON CONFLICT(peer) DO UPDATE SET attempt=excluded.attempt,
                available=excluded.available, leased=1""",
                      (peer, attempt, (started + timedelta(seconds=_LEASE_SECONDS)).isoformat()))
        try:
            disable_fixture(peer)
            seen = observe_fixture(peer)
        except OSError:
            seen = None
        with self.sessions.ledger.transaction() as db:
            now = utc(self.sessions.clock())
            if not db.execute("""SELECT 1 FROM trial_peer_attempts
                    WHERE peer=? AND attempt=? AND leased=1 AND available>?""",
                    (peer, attempt, now.isoformat())).fetchone():
                return "pending"
            # UTC coordinates workers across restarts. A local elapsed-time
            # bound also covers a frozen clock and waiting to reacquire SQLite.
            # Never backdate a confirmation or release another worker's claim.
            elapsed_ns = monotonic_ns() - started_ns
            if (not 0 <= elapsed_ns < _LEASE_SECONDS * 1_000_000_000
                    or now < started or now.isoformat() < requested
                    or not isinstance(seen, PeerObservation) or seen.peer_id != peer
                    or seen.enabled is not False or type(seen.active_connections) is not int
                    or seen.active_connections != 0):
                delay = min(60, 5 * 2 ** min(attempt - 1, 4))
                write_one(db, "UPDATE trial_peer_attempts SET leased=0,available=? WHERE peer=?",
                          ((now + timedelta(seconds=delay)).isoformat(), peer))
                return "pending"
            changed = db.execute("""UPDATE trial_peer_revoke_outbox SET confirmed=?
                WHERE peer=? AND confirmed IS NULL""", (now.isoformat(), peer))
            if changed.rowcount != 1:
                raise RuntimeError("Device revocation confirmation was not recorded")
            write_one(db, "DELETE FROM trial_peer_attempts WHERE peer=?", (peer,))
        return "confirmed"
