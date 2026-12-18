"""Rehearse restoring a trusted synthetic ledger in a private temporary directory.

There is deliberately no restore-in-place operation, file upload or network
entry point. A real recovery would also require external event reconciliation.
"""
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

from renewal import Order, Plan, validate_order
from sqlite_ledger import SQLiteLedger, utc
from storefront import Buyer, receipt_id


def _check_time(value):
    try:
        if isinstance(value, str) and utc(datetime.fromisoformat(value)).isoformat() == value:
            return
    except (ValueError, OverflowError):
        pass
    raise ValueError("Invalid snapshot timestamp")


def _check_charge(channel, charge):
    if not isinstance(charge, str) or receipt_id(channel, charge.partition(":")[2]) != charge:
        raise ValueError("Receipt channel mismatch")


def _check_channel(buyer, currency, approval, charge):
    if buyer.channel == "web":
        if currency != "RUB" or approval is not None:
            raise ValueError("Invalid web checkout")
    else:
        if currency != "XTR" or (charge is not None and approval is None):
            raise ValueError("Invalid Stars checkout")
        if approval is not None and (not isinstance(approval, str)
                                    or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", approval)):
            raise ValueError("Invalid pre-checkout approval")
    if charge is not None:
        _check_charge(buyer.channel, charge)


def _check_checkouts(db, tables):
    if not tables.intersection({"checkouts_v1", "checkout_review"}):
        return  # A ledger without the optional store.
    if not {"checkouts_v1", "checkout_review"} <= tables:
        raise ValueError("Incomplete checkout snapshot")
    # Compare with the order as sold. The current price list may have changed.
    rows = db.execute("""
        SELECT c.id,c.account,c.tg_id,c.code,c.until,c.revision,c.approval,
               o.account,o.days,o.amount,o.currency,coalesce(a.revision,0),p.id
        FROM checkouts_v1 c JOIN orders o ON o.id=c.id
        LEFT JOIN accounts a ON a.id=o.account LEFT JOIN payments p ON p.order_id=c.id
    """)
    for (order, account, user, code, until, revision, approval,
         owner, days, amount, currency, latest, charge) in rows:
        buyer = Buyer(account, user)
        validate_order(Order(order, owner, Plan(code, days, amount, currency)))
        _check_time(until)
        _check_channel(buyer, currency, approval, charge)
        if (owner != account or code != f"d{days}" or type(revision) is not int
                or not 0 <= revision <= latest or (charge is not None and revision == latest)):
            raise ValueError("Inconsistent checkout")
    if db.execute("""SELECT 1 FROM checkouts_v1 c JOIN payments p ON p.order_id=c.id
                     GROUP BY c.account,c.revision HAVING count(*)>1 LIMIT 1""").fetchone():
        raise ValueError("Duplicate paid subscription revision")
    # Charge and refund events can legitimately refer to the same order.
    if db.execute("""SELECT 1 FROM checkout_review r JOIN payments p ON p.id=r.charge
                     WHERE p.order_id<>r.order_id
                     UNION ALL SELECT 1 FROM checkout_review GROUP BY charge
                     HAVING count(DISTINCT order_id)>1 LIMIT 1""").fetchone():
        raise ValueError("Receipt linked to multiple orders")
    for item, kind, received, user in db.execute("""
        SELECT r.charge,r.kind,r.received,c.tg_id
        FROM checkout_review r JOIN checkouts_v1 c ON c.id=r.order_id
    """):
        if kind not in ("charge", "refund"):
            raise ValueError("Unknown reconciliation event")
        _check_charge("web" if user is None else "mini", item)
        _check_time(received)


def _check_state(db, tables):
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
        _check_time(expiry)
    _check_checkouts(db, tables)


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
                tables = {row[0] for row in copy.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                _check_state(copy, tables)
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
                _check_state(copy, tables)
        yield SQLiteLedger(path)
