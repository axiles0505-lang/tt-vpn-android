"""Persistent development ledger and transactional provisioning outbox.

Local SQLite prototype. No live payments, gateway credentials or HTTP writes.
All datetimes must be timezone aware. Production multi-worker operation requires
serialized gateway writes. The read-only queue lives in activation_queue.py.
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from renewal import Renewal, validate_order, validate_receipt


def utc(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timezone-aware time required")
    return value.astimezone(timezone.utc)


def write_one(db, sql, params):
    """Abort the transaction if a required mutation was silently skipped."""
    if db.execute(sql, params).rowcount != 1:
        raise sqlite3.IntegrityError("Required ledger change was not recorded")


class SQLiteLedger:
    def __init__(self, path):
        self.path = str(path)
        if self.path == ":memory:":
            raise ValueError("Use a persistent file")
        with self.transaction(create=True) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS orders (
              id TEXT PRIMARY KEY, account TEXT NOT NULL, days INTEGER NOT NULL,
              amount INTEGER NOT NULL, currency TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS accounts (
              id TEXT PRIMARY KEY, expiry TEXT NOT NULL, revision INTEGER NOT NULL,
              pending INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS payments (
              id TEXT PRIMARY KEY, order_id TEXT NOT NULL UNIQUE REFERENCES orders(id),
              amount INTEGER NOT NULL, currency TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS outbox (
              account TEXT PRIMARY KEY REFERENCES accounts(id),
              revision INTEGER NOT NULL, expiry TEXT NOT NULL);
            """)

    @contextmanager
    def transaction(self, *, create=False):
        # A running worker must not recreate a lost ledger as an empty file.
        mode = "rwc" if create else "rw"
        uri = Path(self.path).absolute().as_uri() + "?mode=" + mode
        db = sqlite3.connect(uri, uri=True, timeout=10)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _state(db, account):
        row = db.execute("SELECT expiry, pending, revision FROM accounts WHERE id=?",
                         (account,)).fetchone()
        return Renewal(datetime.fromisoformat(row[0]), bool(row[1]), row[2]) if row else None

    def add_order(self, order):
        validate_order(order)
        with self.transaction() as db:
            try:
                db.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?)",
                           (order.id, order.account_id, order.plan.days,
                            order.plan.amount_minor, order.plan.currency))
            except sqlite3.IntegrityError:
                raise ValueError("Duplicate order") from None

    def apply_verified_payment(self, payment, now):
        now = utc(now)
        validate_receipt(payment)
        with self.transaction() as db:
            return self._apply_locked(db, payment, now)

    def _apply_locked(self, db, payment, now):
        """Use only with a validated receipt and an open write transaction."""
        order = db.execute("SELECT account, days, amount, currency FROM orders WHERE id=?",
                           (payment.order_id,)).fetchone()
        if not order or order[2:] != (payment.amount_minor, payment.currency):
            raise ValueError("Order or amount mismatch")
        account, days, amount, currency = order
        previous = db.execute("SELECT order_id, amount, currency FROM payments WHERE id=?",
                              (payment.provider_id,)).fetchone()
        if previous:
            if previous != (payment.order_id, amount, currency):
                raise ValueError("Payment identifier conflict")
            return self._state(db, account)
        if db.execute("SELECT 1 FROM payments WHERE order_id=?", (payment.order_id,)).fetchone():
            raise ValueError("Order already paid; reconcile duplicate charge")
        current = self._state(db, account)
        expiry = (max(now, current.expires_at) if current else now) + timedelta(days=days)
        revision = current.revision + 1 if current else 1
        write_one(db, "INSERT INTO payments VALUES (?, ?, ?, ?)",
                  (payment.provider_id, payment.order_id, amount, currency))
        write_one(db, """INSERT INTO accounts VALUES (?, ?, ?, 1)
                   ON CONFLICT(id) DO UPDATE SET expiry=excluded.expiry,
                   revision=excluded.revision, pending=1""",
                  (account, expiry.isoformat(), revision))
        write_one(db, """INSERT INTO outbox VALUES (?, ?, ?)
                   ON CONFLICT(account) DO UPDATE SET revision=excluded.revision,
                   expiry=excluded.expiry""", (account, revision, expiry.isoformat()))
        return Renewal(expiry, True, revision)

    def account_state(self, account_id):
        with self.transaction() as db:
            return self._state(db, account_id)

    def pending_jobs(self):
        with self.transaction() as db:
            rows = db.execute("SELECT account, revision, expiry FROM outbox ORDER BY account").fetchall()
            return [(account, revision, datetime.fromisoformat(expiry))
                    for account, revision, expiry in rows]

    def confirm_gateway_activation(self, account_id, revision, observed_expiry, now):
        now, observed_expiry = utc(now), utc(observed_expiry)
        with self.transaction() as db:
            current = self._state(db, account_id)
            if (not current or current.revision != revision or
                    current.expires_at != observed_expiry or now >= current.expires_at):
                raise ValueError("Gateway confirmation does not match current entitlement")
            if not current.provisioning_pending:
                return current
            return self._confirm_locked(db, account_id, revision, observed_expiry)

    @staticmethod
    def _confirm_locked(db, account, revision, expiry):
        """Complete the matching term and job together after verifying the read-back."""
        key = (account, revision, expiry.isoformat())
        write_one(db, """UPDATE accounts SET pending=0
                       WHERE id=? AND revision=? AND expiry=? AND pending=1""", key)
        write_one(db, "DELETE FROM outbox WHERE account=? AND revision=? AND expiry=?", key)
        return Renewal(expiry, False, revision)
