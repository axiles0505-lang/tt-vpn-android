"""Independent account sessions. No public sign-in, billing or VPN credentials.

A trusted identity verifier enrolls a random installation handle after sign-in.
No hardware identifiers are collected. Session revocation concerns the account
API only. Revoking a gateway peer is a separate operation.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import re
import secrets
from sqlite_ledger import utc, write_one


# An expired login retained as a recovery target must never authenticate.
RETIRED = datetime.min.replace(tzinfo=timezone.utc).isoformat()


class DeviceSessions:
    def __init__(self, ledger, clock, max_devices):
        if type(max_devices) is not int or not 1 <= max_devices <= 100:
            raise ValueError("Device limit must be configured")
        self.ledger, self.clock, self.max_devices = ledger, clock, max_devices
        with ledger.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS sessions_v1 (
                handle TEXT PRIMARY KEY NOT NULL, account TEXT NOT NULL,
                digest BLOB NOT NULL UNIQUE, expires TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS account_sessions ON sessions_v1(account,expires)")
            # Session cleanup must also work in processes without a recovery worker.
            db.execute("""CREATE TABLE IF NOT EXISTS device_recovery_v1 (
                account TEXT PRIMARY KEY NOT NULL,
                lost_handle TEXT NOT NULL REFERENCES sessions_v1(handle) ON DELETE CASCADE,
                digest BLOB NOT NULL UNIQUE,
                expires TEXT NOT NULL)""")

    @staticmethod
    def _digest(token):
        return sha256(token.encode("ascii")).digest()

    def issue(self, authenticated_account):
        """Internal identity service call only. Return raw token just once."""
        with self.ledger.transaction() as db:
            return self.issue_in_transaction(db, authenticated_account)

    def issue_in_transaction(self, db, authenticated_account):
        if not isinstance(authenticated_account, str) or not authenticated_account.strip():
            raise ValueError("Verified identity required")
        handle, token = secrets.token_urlsafe(18), secrets.token_urlsafe(32)
        now = utc(self.clock())
        # A challenge issued near the end of a login can outlast it. Preserve
        # only its reference to the old device until the challenge expires.
        db.execute("""DELETE FROM sessions_v1 WHERE expires<=? AND NOT EXISTS (
            SELECT 1 FROM device_recovery_v1 r WHERE r.account=sessions_v1.account
            AND r.lost_handle=sessions_v1.handle AND r.expires>?)""",
            (now.isoformat(), now.isoformat()))
        db.execute("UPDATE sessions_v1 SET expires=? WHERE expires<=? AND expires<>?",
                   (RETIRED, now.isoformat(), RETIRED))
        count, = db.execute("SELECT COUNT(*) FROM sessions_v1 WHERE account=? AND expires>?",
                            (authenticated_account, now.isoformat())).fetchone()
        if count >= self.max_devices:
            raise ValueError("Session limit reached")
        write_one(db, "INSERT INTO sessions_v1 VALUES (?,?,?,?)", (
            handle, authenticated_account, self._digest(token),
            (now + timedelta(minutes=15)).isoformat()))
        return handle, token

    @staticmethod
    def valid_token(token):
        return isinstance(token, str) and re.fullmatch(r"[a-zA-Z0-9_-]{43}", token) is not None

    def active_in_transaction(self, db, token, now):
        """A committed expiry observation is final even if the clock goes back.

        Callers read the time under the write lock and commit a negative
        result too. Every delegation also checks the issuer's expiry.
        Keep the handle for any outstanding device recovery challenge.
        """
        row = db.execute("SELECT handle,account,expires FROM sessions_v1 WHERE digest=?",
                         (self._digest(token),)).fetchone()
        if row and row[2] <= now.isoformat():
            if row[2] != RETIRED:
                write_one(db, "UPDATE sessions_v1 SET expires=? WHERE handle=? AND expires=?",
                          (RETIRED, row[0], row[2]))
            return None
        return row

    def resolve(self, token):
        if not self.valid_token(token):
            return None
        with self.ledger.transaction() as db:
            row = self.active_in_transaction(db, token, utc(self.clock()))
            return row[1] if row else None

    def revoke(self, authenticated_account, handle):
        with self.ledger.transaction() as db:
            key = (authenticated_account, handle)
            # Repeated revocations are harmless, but an existing session
            # must actually be deleted under the same ledger write lock.
            if db.execute("SELECT 1 FROM sessions_v1 WHERE account=? AND handle=?", key).fetchone():
                write_one(db, "DELETE FROM sessions_v1 WHERE account=? AND handle=?", key)
