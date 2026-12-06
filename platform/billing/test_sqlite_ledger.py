import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from renewal import Order, Plan, VerifiedPayment
from sqlite_ledger import SQLiteLedger


class SQLiteLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "ledger.db"
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.ledger = SQLiteLedger(self.path)

    def pay(self, n):
        self.ledger.add_order(Order(f"o{n}", "account", Plan("demo", 30, 19900)))
        return self.ledger.apply_verified_payment(
            VerifiedPayment(f"p{n}", f"o{n}", 19900, "RUB", True), self.now)

    def test_paid_order_and_job_survive_restart(self):
        state = self.pay(1)
        restarted = SQLiteLedger(self.path)
        self.assertEqual(restarted.account_state("account"), state)
        self.assertEqual(restarted.pending_jobs(), [("account", 1, state.expires_at)])
        self.assertEqual(restarted.apply_verified_payment(
            VerifiedPayment("p1", "o1", 19900, "RUB", True), self.now), state)

    def test_activation_clears_job_persistently(self):
        state = self.pay(1)
        self.ledger.confirm_gateway_activation("account", 1, state.expires_at, self.now)
        restarted = SQLiteLedger(self.path)
        self.assertEqual(restarted.pending_jobs(), [])
        self.assertFalse(restarted.account_state("account").provisioning_pending)

    def test_renewal_replaces_job_and_rejects_stale_confirmation(self):
        first = self.pay(1)
        second = self.pay(2)
        with self.assertRaises(ValueError):
            self.ledger.confirm_gateway_activation("account", 1, first.expires_at, self.now)
        self.assertEqual(self.ledger.pending_jobs(), [("account", 2, second.expires_at)])
        self.assertEqual(second.expires_at, self.now + timedelta(days=60))

    def test_wrong_payment_leaves_no_entitlement_or_job(self):
        self.ledger.add_order(Order("o1", "account", Plan("demo", 30, 19900)))
        with self.assertRaises(ValueError):
            self.ledger.apply_verified_payment(
                VerifiedPayment("p1", "o1", 100, "RUB", True), self.now)
        self.assertIsNone(self.ledger.account_state("account"))
        self.assertEqual(self.ledger.pending_jobs(), [])

    def test_transaction_rollback_on_outbox_failure(self):
        self.ledger.add_order(Order("o1", "account", Plan("demo", 30, 19900)))
        with self.ledger.transaction() as db:
            db.execute("CREATE TRIGGER fail_job BEFORE INSERT ON outbox BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        import sqlite3
        payment = VerifiedPayment("p1", "o1", 19900, "RUB", True)
        with self.assertRaises(sqlite3.IntegrityError):
            self.ledger.apply_verified_payment(payment, self.now)
        self.assertIsNone(self.ledger.account_state("account"))
        with self.ledger.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 0)
            db.execute("DROP TRIGGER fail_job")
        self.ledger.apply_verified_payment(payment, self.now)
        self.assertEqual(len(self.ledger.pending_jobs()), 1)
