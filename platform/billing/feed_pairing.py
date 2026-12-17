"""Short-lived, feed-only delegation for the isolated store."""
from datetime import timedelta
import re
import secrets

from sqlite_ledger import utc
from storefront import Buyer


class FeedPairing:
    def __init__(self, sessions):
        self.sessions = sessions
        with sessions.ledger.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS feed_pairing (
                issuer TEXT PRIMARY KEY NOT NULL REFERENCES sessions_v1(handle) ON DELETE CASCADE,
                code_hash BLOB UNIQUE, deadline TEXT NOT NULL, feed_hash BLOB UNIQUE,
                CHECK ((code_hash IS NULL) != (feed_hash IS NULL)))""")

    def issue(self, token):
        code = secrets.token_urlsafe(24)
        with self.sessions.ledger.transaction() as db:
            now = utc(self.sessions.clock())
            session = db.execute("SELECT handle, expires FROM sessions_v1 WHERE digest=? AND expires>?",
                                 (self.sessions._digest(token), now.isoformat())).fetchone()
            if not session:
                raise PermissionError()
            handle, expires = session
            deadline = min(expires, (now + timedelta(minutes=2)).isoformat())
            db.execute("""INSERT INTO feed_pairing VALUES (?,?,?,NULL)
                          ON CONFLICT(issuer) DO UPDATE SET code_hash=excluded.code_hash,
                          deadline=excluded.deadline, feed_hash=NULL""",
                       (handle, self.sessions._digest(code), deadline))
        return {"code": code, "expires_at": deadline}

    def exchange(self, code):
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32}", code):
            raise PermissionError()
        token = secrets.token_urlsafe(32)
        with self.sessions.ledger.transaction() as db:
            now = utc(self.sessions.clock()).isoformat()
            # Consume and delegate in one write, even across competing processes.
            changed = db.execute("""UPDATE feed_pairing SET code_hash=NULL, feed_hash=?
                WHERE code_hash=? AND deadline>? AND issuer IN
                (SELECT handle FROM sessions_v1 WHERE expires>?)""",
                (self.sessions._digest(token), self.sessions._digest(code), now, now))
            if changed.rowcount != 1:
                raise PermissionError()
        return token

    def resolve(self, token):
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        with self.sessions.ledger.transaction() as db:
            row = db.execute("""SELECT account FROM sessions_v1 JOIN feed_pairing
                ON handle=issuer WHERE feed_hash=? AND expires>?""",
                (self.sessions._digest(token), utc(self.sessions.clock()).isoformat())).fetchone()
            return Buyer(row[0]) if row else None
