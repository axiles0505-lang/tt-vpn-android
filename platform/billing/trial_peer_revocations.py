"""Device-scoped revocation contract for the isolated TT VPN trial.

There is no network transport and no live panel adapter. Only an internal,
authorized device replacement may enqueue a binding. A confirmed row means a
fixture read-back observed the exact peer disabled with no active sessions.
"""
from dataclasses import dataclass
import secrets

from sqlite_ledger import utc


@dataclass(frozen=True)
class PeerBinding:
    account: str
    handle: str
    peer_id: str


@dataclass(frozen=True)
class PeerObservation:
    peer_id: str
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
            db.execute("INSERT INTO trial_peer_bindings VALUES (?,?,?)",
                       (peer, handle, account))
            return PeerBinding(account, handle, peer)

    def queue_in_transaction(self, db, account, handle):
        # Keep the binding after session deletion; never reassign it to a new device.
        db.execute("""INSERT INTO trial_peer_revoke_outbox (peer,requested)
            SELECT peer,? FROM trial_peer_bindings WHERE account=? AND handle=?
            ON CONFLICT(peer) DO NOTHING""",
            (utc(self.sessions.clock()).isoformat(), account, handle))

    def pending(self):
        with self.sessions.ledger.transaction() as db:
            rows = db.execute("""SELECT b.account,b.handle,b.peer
                FROM trial_peer_revoke_outbox q JOIN trial_peer_bindings b ON b.peer=q.peer
                WHERE q.confirmed IS NULL ORDER BY q.requested, q.peer""").fetchall()
        return [PeerBinding(*row) for row in rows]

    def process_next(self, disable_fixture, observe_fixture):
        """Fixture-only callbacks. A retry may disable the same immutable peer twice."""
        queued = self.pending()
        if not queued:
            return "idle"
        job = queued[0]
        try:
            disable_fixture(job.peer_id)
            seen = observe_fixture(job.peer_id)
        except OSError:
            return "pending"
        if (not isinstance(seen, PeerObservation) or seen.peer_id != job.peer_id
                or seen.enabled is not False or type(seen.active_connections) is not int
                or seen.active_connections != 0):
            return "pending"
        with self.sessions.ledger.transaction() as db:
            db.execute("""UPDATE trial_peer_revoke_outbox SET confirmed=?
                WHERE peer=? AND confirmed IS NULL""",
                (utc(self.sessions.clock()).isoformat(), job.peer_id))
        return "confirmed"
