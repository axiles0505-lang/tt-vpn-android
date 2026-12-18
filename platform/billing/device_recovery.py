"""Isolated device replacement after identity verification, with no public route.

A future independently verified recovery channel must bind the owner and target
installation before calling issue. Never pass an email/handle from a public
request directly to this service. This does not revoke a live VPN peer.
"""
import re
import secrets
from datetime import timedelta

from sqlite_ledger import utc, write_one
from trial_peer_revocations import TrialPeerRevocations


class DeviceRecovery:
    def __init__(self, sessions, trial_peers=None):
        if trial_peers is not None and trial_peers.sessions is not sessions:
            raise ValueError("Revocation queue must share the session ledger")
        self.sessions = sessions
        # A binding survives a process restart. Enqueuing is part of recovery
        # even when no gateway worker is running in this process.
        self.trial_peers = trial_peers if trial_peers is not None else TrialPeerRevocations(sessions)
        with sessions.ledger.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS device_recovery_v1 (
                account TEXT PRIMARY KEY NOT NULL,
                lost_handle TEXT NOT NULL REFERENCES sessions_v1(handle) ON DELETE CASCADE,
                digest BLOB NOT NULL UNIQUE,
                expires TEXT NOT NULL)""")

    def issue_for_verified_account(self, account, lost_handle):
        """For a trusted identity verifier only; code delivered out of band."""
        if (not isinstance(account, str) or not account.strip()
                or not isinstance(lost_handle, str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{24}", lost_handle)):
            raise PermissionError("Verified recovery target required")
        code = secrets.token_urlsafe(32)
        with self.sessions.ledger.transaction() as db:
            now = utc(self.sessions.clock())
            if not db.execute("SELECT 1 FROM sessions_v1 WHERE account=? AND handle=?",
                              (account, lost_handle)).fetchone():
                raise PermissionError("Verified recovery target required")
            db.execute("DELETE FROM device_recovery_v1 WHERE expires<=?", (now.isoformat(),))
            write_one(db, """INSERT INTO device_recovery_v1 VALUES (?,?,?,?)
                ON CONFLICT(account) DO UPDATE SET lost_handle=excluded.lost_handle,
                digest=excluded.digest, expires=excluded.expires""",
                (account, lost_handle, self.sessions._digest(code),
                 (now + timedelta(minutes=10)).isoformat()))
        return code

    def redeem(self, code):
        """Consume once and atomically replace only the chosen account session."""
        if not isinstance(code, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", code):
            raise PermissionError("Recovery unavailable")
        with self.sessions.ledger.transaction() as db:
            row = db.execute("""SELECT account,lost_handle FROM device_recovery_v1
                WHERE digest=? AND expires>?""",
                (self.sessions._digest(code), utc(self.sessions.clock()).isoformat())).fetchone()
            if not row:
                raise PermissionError("Recovery unavailable")
            account, handle = row
            self.trial_peers.queue_in_transaction(db, account, handle)
            changed = db.execute("DELETE FROM sessions_v1 WHERE account=? AND handle=?",
                                 (account, handle))
            if changed.rowcount != 1:
                raise PermissionError("Recovery unavailable")
            # Cascades remove the recovery challenge, feed grant and old Mini
            # session if present. Any failure to issue the new session rolls
            # back the deletion, including all cascades.
            return self.sessions.issue_in_transaction(db, account)
