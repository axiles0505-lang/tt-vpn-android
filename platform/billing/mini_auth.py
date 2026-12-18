"""One-time Mini App sign-in for previously linked independent accounts."""
import re

from pilot_identity import unique_object, verify_init_data
from sqlite_ledger import utc
from storefront import Buyer, telegram_user


class MiniAuth:
    def __init__(self, ledger, sessions, bot_secret):
        self.ledger, self.sessions, self._secret = ledger, sessions, bot_secret
        with ledger.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS mini_binding (
                    tg_id INTEGER PRIMARY KEY, account TEXT NOT NULL UNIQUE);
                CREATE TABLE IF NOT EXISTS mini_nonce (
                    digest BLOB PRIMARY KEY, expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS mini_sessions (
                    handle TEXT PRIMARY KEY REFERENCES sessions_v1(handle) ON DELETE CASCADE,
                    tg_id INTEGER NOT NULL REFERENCES mini_binding(tg_id));
            """)

    def bind_verified(self, account, tg_id):
        """Trusted provisioning fixture only. No public linking or auto-merging."""
        buyer = Buyer(account, telegram_user(tg_id))
        with self.ledger.transaction() as db:
            db.execute("INSERT INTO mini_binding VALUES (?,?)", (buyer.tg_id, buyer.account))

    def exchange(self, raw):
        with self.ledger.transaction() as db:
            now = utc(self.sessions.clock())
            uid, nonce = verify_init_data(raw, self._secret, now)
            match = db.execute("SELECT account FROM mini_binding WHERE tg_id=?", (uid,)).fetchone()
            if not match:
                raise ValueError("No verified binding")
            ts = int(now.timestamp())
            db.execute("DELETE FROM mini_nonce WHERE expires<=?", (ts,))
            if not db.execute("INSERT OR IGNORE INTO mini_nonce VALUES (?,?)",
                              (nonce, ts + 300)).rowcount:
                raise ValueError("Replayed launch")
            handle, token = self.sessions.issue_in_transaction(db, match[0])
            db.execute("INSERT INTO mini_sessions VALUES (?,?)", (handle, uid))
            return token

    def resolve(self, token):
        if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
            return None
        with self.ledger.transaction() as db:
            row = db.execute("""SELECT s.account,m.tg_id FROM sessions_v1 s
                LEFT JOIN mini_sessions m ON m.handle=s.handle
                WHERE s.digest=? AND s.expires>?""",
                (self.sessions._digest(token), utc(self.sessions.clock()).isoformat())).fetchone()
            return Buyer(*row) if row else None
