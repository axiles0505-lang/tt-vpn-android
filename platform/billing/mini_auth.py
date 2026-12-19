"""One-time Mini App sign-in for previously linked independent accounts."""
from pilot_identity import unique_object, verify_init_data
from sqlite_ledger import utc, write_one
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
            write_one(db, "INSERT INTO mini_binding VALUES (?,?)", (buyer.tg_id, buyer.account))

    def exchange(self, raw):
        with self.ledger.transaction() as db:
            now = utc(self.sessions.clock())
            uid, nonce = verify_init_data(raw, self._secret, now)
            match = db.execute("SELECT account FROM mini_binding WHERE tg_id=?", (uid,)).fetchone()
            if not match:
                raise ValueError("No verified binding")
            ts = int(now.timestamp())
            db.execute("DELETE FROM mini_nonce WHERE expires<=?", (ts,))
            # BEGIN IMMEDIATE serializes the replay check with all three
            # writes. A skipped write is a storage error, not a replay.
            if db.execute("SELECT 1 FROM mini_nonce WHERE digest=?", (nonce,)).fetchone():
                raise ValueError("Replayed launch")
            write_one(db, "INSERT INTO mini_nonce VALUES (?,?)", (nonce, ts + 300))
            handle, token = self.sessions.issue_in_transaction(db, match[0])
            # resolve() treats sessions without this row as web sessions.
            # Roll back the entire login instead of issuing the wrong channel.
            write_one(db, "INSERT INTO mini_sessions VALUES (?,?)", (handle, uid))
            return token

    def resolve(self, token):
        if not self.sessions.valid_token(token):
            return None
        with self.ledger.transaction() as db:
            session = self.sessions.active_in_transaction(db, token, utc(self.sessions.clock()))
            if not session:
                return None
            handle, account, _ = session
            row = db.execute("SELECT tg_id FROM mini_sessions WHERE handle=?", (handle,)).fetchone()
            return Buyer(account, row[0] if row else None)
