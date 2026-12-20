"""Private, single-node test keystore. No network or administration endpoint."""
from contextlib import closing, contextmanager
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3

# Last UTC second representable by the ledger's datetime format.
MAX_EPOCH = 253402300799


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
        if (type(expiry) is not int or type(now) is not int
                or not 0 <= now < expiry <= MAX_EPOCH):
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

    def retire_due(self, now):
        """Retire expired credentials without waiting for another login.

        For this small fixture the revoked rows are also the retry record.
        Return peer IDs only, including earlier retirements, in case the
        worker died before it could enqueue them in the separate ledger.
        """
        if type(now) is not int or not 0 <= now <= MAX_EPOCH:
            raise ValueError("Invalid trial clock")
        due = "revoked=0 AND typeof(expiry)='integer' AND expiry BETWEEN 1 AND ?"
        with self._db() as db:
            db.execute("UPDATE device_keys SET revoked=1 WHERE " + due, (now,))
            if db.execute("SELECT 1 FROM device_keys WHERE " + due + " LIMIT 1", (now,)).fetchone():
                raise sqlite3.IntegrityError("Incomplete trial key expiry")
            return frozenset(peer for peer, in db.execute(
                "SELECT peer FROM device_keys WHERE revoked=1"))

    def admit(self, token, now):
        if type(now) is not int or not 0 <= now <= MAX_EPOCH:
            return None
        return self.admit_current(token, lambda: now)

    def admit_current(self, token, clock):
        """Sample the decision time after any wait for the node database."""
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        digest = hashlib.sha256(token.encode("ascii")).digest()
        try:
            with self._db() as db:
                row = db.execute("SELECT peer,expiry FROM device_keys WHERE digest=? AND revoked=0",
                                 (digest,)).fetchone()
                if row is None or type(row[1]) is not int or not 0 < row[1] <= MAX_EPOCH:
                    return None
                peer, expiry = row
                now = clock()
                if type(now) is not int or not 0 <= now <= MAX_EPOCH:
                    return None
                if now < expiry:
                    return peer
                # Only the presented key is retired. A clock correction or
                # later account renewal cannot revive a committed expiry.
                changed = db.execute("""UPDATE device_keys SET revoked=1
                    WHERE peer=? AND digest=? AND expiry=? AND revoked=0""",
                    (peer, digest, expiry))
                if changed.rowcount != 1:
                    raise sqlite3.IntegrityError("Trial expiry was not recorded")
                return None
        except sqlite3.Error:
            return None  # Missing, locked, corrupt or incompatible store: no access.
