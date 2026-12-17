"""One-time Mini App sign-in for previously linked independent accounts."""
from hashlib import sha256
import hmac
import json
import re
from urllib.parse import parse_qsl

from sqlite_ledger import utc
from storefront import Buyer, telegram_user


def unique_object(items):
    values = dict(items)
    if len(values) != len(items):
        raise ValueError("Duplicate field")
    return values


def verify_init_data(raw, bot_secret, now):
    if (not isinstance(raw, str) or not 1 <= len(raw) <= 8192 or not raw.isascii()
            or re.search(r"%(?![0-9a-fA-F]{2})", raw)
            or not isinstance(bot_secret, bytes) or len(bot_secret) < 16):
        raise ValueError("Invalid launch data")
    fields = unique_object(parse_qsl(raw, keep_blank_values=True, strict_parsing=True,
                                     max_num_fields=32, errors="strict"))
    signature = fields.pop("hash", "")
    if (not re.fullmatch(r"[a-f0-9]{64}", signature)
            or any(not re.fullmatch(r"[a-z0-9_]+", k) or "\n" in v or "\r" in v
                   for k, v in fields.items())):
        raise ValueError("Malformed launch")
    data = "\n".join(f"{k}={fields[k]}" for k in sorted(fields)).encode()
    secret = hmac.digest(b"WebAppData", bot_secret, "sha256")
    if not hmac.compare_digest(hmac.digest(secret, data, "sha256").hex(), signature):
        raise ValueError("Untrusted launch")
    date = fields.get("auth_date", "")
    if not re.fullmatch(r"[0-9]{1,12}", date) or not 0 <= int(now.timestamp()) - int(date) < 300:
        raise ValueError("Expired launch")
    user = json.loads(fields.get("user", "{}"), object_pairs_hook=unique_object)
    if not isinstance(user, dict) or user.get("is_bot", False) is not False:
        raise ValueError("User required")
    return telegram_user(user.get("id")), sha256(data).digest()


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
