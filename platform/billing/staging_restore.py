"""Rehearse restoring a trusted synthetic ledger in a private temporary directory.

There is deliberately no restore-in-place operation, file upload or network
entry point. A real recovery would also require external event reconciliation.
"""
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from sqlite_ledger import SQLiteLedger, utc


def _check_state(db):
    if (db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchone()):
        raise ValueError("Invalid SQLite snapshot")
    # Consistent pages and valid foreign keys alone do not ensure that a
    # renewal was recorded together with exactly the right activation job.
    if db.execute("""
        SELECT 1 FROM payments p JOIN orders o ON o.id=p.order_id
        LEFT JOIN accounts a ON a.id=o.account
        WHERE a.id IS NULL OR p.amount<>o.amount OR p.currency<>o.currency
        LIMIT 1
    """).fetchone():
        raise ValueError("Inconsistent receipt")
    if db.execute("""
        WITH terms AS (
            SELECT o.account, count(*) AS n FROM payments p
            JOIN orders o ON o.id=p.order_id GROUP BY o.account
        )
        SELECT 1 FROM accounts a
        LEFT JOIN terms t ON t.account=a.id
        LEFT JOIN outbox j ON j.account=a.id
        WHERE t.n IS NULL OR t.n<>a.revision OR a.pending NOT IN (0,1)
           OR (a.pending=0 AND j.account IS NOT NULL)
           OR (a.pending=1 AND (j.account IS NULL OR j.revision<>a.revision OR j.expiry<>a.expiry))
        LIMIT 1
    """).fetchone():
        raise ValueError("Inconsistent entitlement or activation queue")
    for expiry, in db.execute("SELECT expiry FROM accounts"):
        if utc(datetime.fromisoformat(expiry)).isoformat() != expiry:
            raise ValueError("Non-canonical expiry")


def _check_reset(db, tables):
    # Check the result of the cleanup, including tables normally emptied by
    # cascades. Keep replay nonces, retry delays and operator holds intact.
    for table in ("sessions_v1", "mini_sessions", "feed_pairing", "device_recovery_v1"):
        if table in tables and db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
            raise ValueError("Restored copy retained account access")
    if "activation_claims" in tables and db.execute(
            "SELECT 1 FROM activation_claims WHERE token<>'' LIMIT 1").fetchone():
        raise ValueError("Restored copy retained an activation lease")
    if "trial_peer_attempts" in tables and db.execute(
            "SELECT 1 FROM trial_peer_attempts WHERE leased<>0 LIMIT 1").fetchone():
        raise ValueError("Restored copy retained a device lease")


@contextmanager
def restored_copy(ledger):
    """Yield a disposable copy. The source must be a local test fixture."""
    source = Path(ledger.path).resolve(strict=True).as_uri() + "?mode=ro"
    with TemporaryDirectory(prefix="tt-restore-") as directory:
        path = Path(directory) / "restored.db"
        with closing(sqlite3.connect(source, uri=True)) as original, \
                closing(sqlite3.connect(path)) as copy:
            original.backup(copy)
            copy.execute("PRAGMA foreign_keys=ON")
            copy.execute("PRAGMA secure_delete=ON")
            with copy:
                _check_state(copy)
                tables = {row[0] for row in copy.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                # Sessions may have been revoked since a snapshot was made.
                if "sessions_v1" in tables:
                    copy.execute("DELETE FROM sessions_v1")
                if "trial_peer_attempts" in tables:
                    # The original workers cannot finish on the restored copy.
                    # Make abandoned attempts due, but preserve transport backoff.
                    copy.execute("UPDATE trial_peer_attempts SET leased=0,available='' WHERE leased=1")
                if "activation_claims" in tables:
                    # Invalidate outstanding leases from the previous process.
                    # Retain transport backoff, manual holds and attempt counts.
                    copy.execute("""UPDATE activation_claims SET token='', retry_at=''
                                 WHERE blocked=0 AND token<>''""")
                _check_reset(copy, tables)
                _check_state(copy)
        yield SQLiteLedger(path)
