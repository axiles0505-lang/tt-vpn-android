"""Independent account sessions. No public sign-in, billing or VPN credentials.

A trusted identity verifier enrolls a random installation handle after sign-in.
No hardware identifiers are collected. Session revocation concerns the account
API only. Revoking a gateway peer is a separate operation.
"""
from datetime import timedelta
from hashlib import sha256
import re
import secrets
from sqlite_ledger import utc, write_one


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
        db.execute("DELETE FROM sessions_v1 WHERE expires<=?", (now.isoformat(),))
        count, = db.execute("SELECT COUNT(*) FROM sessions_v1 WHERE account=?",
                            (authenticated_account,)).fetchone()
        if count >= self.max_devices:
            raise ValueError("Session limit reached")
        write_one(db, "INSERT INTO sessions_v1 VALUES (?,?,?,?)", (
            handle, authenticated_account, self._digest(token),
            (now + timedelta(minutes=15)).isoformat()))
        return handle, token

    def resolve(self, token):
        if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
            return None
        with self.ledger.transaction() as db:
            row = db.execute("SELECT account FROM sessions_v1 WHERE digest=? AND expires>?",
                             (self._digest(token), utc(self.clock()).isoformat())).fetchone()
            return row[0] if row else None

    def revoke(self, authenticated_account, handle):
        with self.ledger.transaction() as db:
            key = (authenticated_account, handle)
            # Repeated revocations are harmless, but an existing session
            # must actually be deleted under the same ledger write lock.
            if db.execute("SELECT 1 FROM sessions_v1 WHERE account=? AND handle=?", key).fetchone():
                write_one(db, "DELETE FROM sessions_v1 WHERE account=? AND handle=?", key)
