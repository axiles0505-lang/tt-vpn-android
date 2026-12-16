"""Isolated recovery of synthetic account, receipt, lease and session data."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from activation_queue import ActivationQueue
from device_sessions import DeviceSessions
from remnawave_adapter import GatewayBinding
from renewal import Order, Plan, VerifiedPayment
from sqlite_ledger import SQLiteLedger
from staging_restore import restored_copy


class RestoreTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = datetime(2026, 12, 16, tzinfo=timezone.utc)
        self.ledger = SQLiteLedger(Path(directory.name) / "synthetic #1.db")
        self.ledger.add_order(Order("order", "demo", Plan("plan", 30, 100)))
        self.receipt = VerifiedPayment("receipt", "order", 100, "RUB", True)
        self.paid = self.ledger.apply_verified_payment(self.receipt, self.now)

    def clock(self):
        return self.now

    def queue(self):
        queue = ActivationQueue(self.ledger)
        queue.bind(GatewayBinding("demo", 1, "test"))
        return queue

    def panel(self, path):
        self.assertEqual(path, "/api/users/by-username/test")
        return {"response": {"username": "test", "id": 1, "status": "ACTIVE",
                             "expireAt": self.paid.expires_at.isoformat()}}

    def test_inflight_copy_requires_new_session_and_new_lease(self):
        sessions = DeviceSessions(self.ledger, self.clock, 1)
        handle, token = sessions.issue("demo")
        original = self.queue()
        old = original.claim(self.now)
        with restored_copy(self.ledger) as restored:
            path = Path(restored.path)
            self.assertEqual(sessions.resolve(token), "demo")
            sessions.revoke("demo", handle)
            fresh = DeviceSessions(restored, self.clock, 1)
            self.assertIsNone(fresh.resolve(token))
            _, new_token = fresh.issue("demo")
            self.assertEqual(fresh.resolve(new_token), "demo")
            self.assertIsNone(sessions.resolve(new_token))
            queue = ActivationQueue(restored)
            with self.assertRaises(ValueError):
                queue.defer(old, self.now)
            self.assertEqual(queue.verify_next(self.panel, self.clock), "confirmed")
            reopened = SQLiteLedger(restored.path)
            replayed = reopened.apply_verified_payment(self.receipt, self.now)
            self.assertEqual(replayed.expires_at, self.paid.expires_at)
            self.assertEqual(replayed.revision, 1)
            self.assertFalse(replayed.provisioning_pending)
            self.assertEqual(reopened.pending_jobs(), [])
            self.assertTrue(self.ledger.account_state("demo").provisioning_pending)
            self.assertIsNone(original.claim(self.now))
        self.assertFalse(path.exists())

    def test_deferred_work_keeps_its_backoff(self):
        queue = self.queue()
        queue.defer(queue.claim(self.now), self.now)
        with restored_copy(self.ledger) as restored:
            worker = ActivationQueue(restored)
            self.assertIsNone(worker.claim(self.now))
            self.now += timedelta(seconds=15)
            self.assertEqual(worker.verify_next(self.panel, self.clock), "confirmed")

    def test_review_hold_survives_restore(self):
        queue = self.queue()
        queue.defer(queue.claim(self.now), self.now, review=True)
        with restored_copy(self.ledger) as restored:
            worker = ActivationQueue(restored)
            self.now += timedelta(hours=2)
            self.assertIsNone(worker.claim(self.now))
            self.assertTrue(worker.resume_reviewed("demo", 1))
            self.assertEqual(worker.verify_next(self.panel, self.clock), "confirmed")
            self.assertIsNone(queue.claim(self.now))

    def test_legacy_ledger_without_session_or_claim_tables(self):
        self.ledger.confirm_gateway_activation("demo", 1, self.paid.expires_at, self.now)
        with restored_copy(self.ledger) as restored:
            self.assertEqual(restored.account_state("demo"), self.ledger.account_state("demo"))
            self.assertEqual(restored.pending_jobs(), [])

    def test_only_committed_state_is_visible_during_a_writer_transaction(self):
        class Interrupted(Exception):
            pass

        with self.assertRaises(Interrupted):
            with self.ledger.transaction() as writer:
                writer.execute("UPDATE accounts SET pending=0 WHERE id='demo'")
                with restored_copy(self.ledger) as restored:
                    self.assertEqual(restored.account_state("demo"), self.paid)
                    self.assertEqual(restored.pending_jobs(), [("demo", 1, self.paid.expires_at)])
                raise Interrupted()
        self.assertEqual(self.ledger.account_state("demo"), self.paid)

    def test_refuse_inconsistent_copies_before_use(self):
        for sql in ("DELETE FROM outbox", "UPDATE outbox SET revision=2",
                    "UPDATE payments SET amount=101", "DELETE FROM payments",
                    "UPDATE accounts SET pending=0"):
            with self.subTest(sql=sql), restored_copy(self.ledger) as broken:
                with broken.transaction() as db:
                    db.execute(sql)
                with self.assertRaises(ValueError):
                    with restored_copy(broken):
                        self.fail("An inconsistent snapshot was exposed")
        self.assertEqual(self.ledger.account_state("demo"), self.paid)
