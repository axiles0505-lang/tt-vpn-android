"""Private, single-node test keystore. No network or administration endpoint."""
from contextlib import closing, contextmanager
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3


class TrialGatewayKeys:
    def __init__(self, path):
        # Construction reopens only; the db is never silently initialized after loss.
        self.uri = Path(path).absolute().as_uri() + "?mode=rw"

    @classmethod
    def create(cls, path):
        # Operator-controlled private directory (TemporaryDirectory for the smoke).
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        result = cls(path)
        with result._db() as db:
            db.execute("""CREATE TABLE device_keys (
                peer TEXT PRIMARY KEY NOT NULL, digest BLOB NOT NULL UNIQUE,
                expiry INTEGER NOT NULL, revoked INTEGER NOT NULL CHECK(revoked IN (0,1)))""")
        return result

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.uri, uri=True, timeout=1)) as db, db:
            yield db

    def issue(self, peer, expiry, now):
        # No refresh/unrevoke/upsert here. A replacement needs its own immutable ID.
        if not isinstance(peer, str) or not re.fullmatch(r"trial-[A-Za-z0-9_-]{32}", peer):
            raise ValueError("Invalid fixture peer")
        if type(expiry) is not int or type(now) is not int or now >= expiry:
            raise ValueError("Invalid test subscription expiry")
        token = secrets.token_urlsafe(32)
        with self._db() as db:
            inserted = db.execute("INSERT INTO device_keys VALUES (?,?,?,0)",
                                  (peer, hashlib.sha256(token.encode("ascii")).digest(), expiry))
            if inserted.rowcount != 1:
                raise sqlite3.IntegrityError("Trial device access was not recorded")
        return token

    def revoke(self, peer):
        with self._db() as db:
            if db.execute("UPDATE device_keys SET revoked=1 WHERE peer=?", (peer,)).rowcount != 1:
                raise KeyError("Unknown fixture peer")

    def revoked(self, peer):
        with self._db() as db:
            row = db.execute("SELECT revoked FROM device_keys WHERE peer=?", (peer,)).fetchone()
        if row is None:
            raise KeyError("Unknown fixture peer")
        return row[0] == 1

    def admit(self, token, now):
        if (type(now) is not int or not isinstance(token, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token)):
            return None
        try:
            with self._db() as db:
                row = db.execute("SELECT peer FROM device_keys WHERE digest=? AND revoked=0 AND expiry>?",
                                 (hashlib.sha256(token.encode("ascii")).digest(), now)).fetchone()
        except sqlite3.Error:
            return None  # Missing, locked, corrupt or incompatible store: no access.
        return row[0] if row else None
