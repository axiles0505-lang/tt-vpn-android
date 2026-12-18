"""Short-lived, feed-only delegation for the isolated store."""
from datetime import timedelta
import re
import secrets

from sqlite_ledger import utc, write_one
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
            # The cabinet's earlier summary is advisory. Recheck under the same
            # write lock as rotation, including the end of the paid period.
            session = db.execute("""SELECT s.handle, min(s.expires, a.expiry)
                FROM sessions_v1 s JOIN accounts a ON a.id=s.account
                WHERE s.digest=? AND s.expires>? AND a.expiry>? AND a.pending=0""",
                (self.sessions._digest(token), now.isoformat(), now.isoformat())).fetchone()
            if not session:
                raise PermissionError()
            handle, expires = session
            deadline = min(expires, (now + timedelta(minutes=2)).isoformat())
            write_one(db, """INSERT INTO feed_pairing VALUES (?,?,?,NULL)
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
            # Exactly one hash is present. Replace the code deadline with the
            # grant's own upper bound, so a later renewal cannot revive it.
            changed = db.execute("""UPDATE feed_pairing
                SET code_hash=NULL, feed_hash=?, deadline=min(s.expires, a.expiry)
                FROM sessions_v1 s JOIN accounts a ON a.id=s.account
                WHERE issuer=s.handle AND code_hash=? AND deadline>?
                  AND s.expires>? AND a.expiry>? AND a.pending=0""",
                (self.sessions._digest(token), self.sessions._digest(code), now, now, now))
            if changed.rowcount != 1:
                raise PermissionError()
        return token

    def resolve(self, token):
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        with self.sessions.ledger.transaction() as db:
            now = utc(self.sessions.clock()).isoformat()
            row = db.execute("""SELECT s.account FROM feed_pairing f
                JOIN sessions_v1 s ON s.handle=f.issuer JOIN accounts a ON a.id=s.account
                WHERE f.feed_hash=? AND f.deadline>? AND s.expires>?
                  AND a.expiry>? AND a.pending=0""",
                (self.sessions._digest(token), now, now, now)).fetchone()
            return Buyer(row[0]) if row else None
