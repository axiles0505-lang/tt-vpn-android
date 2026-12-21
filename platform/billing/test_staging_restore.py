"""Isolated recovery of synthetic account, receipt, lease and session data."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from activation_queue import ActivationQueue
from device_recovery import DeviceRecovery
from device_sessions import DeviceSessions
from feed_pairing import FeedPairing
from remnawave_adapter import GatewayBinding
from renewal import Order, Plan, VerifiedPayment
from sqlite_ledger import SQLiteLedger
from staging_restore import restored_copy
from trial_peer_revocations import PeerObservation, TrialPeerRevocations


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
            for file in (path, Path(self.ledger.path)):
                self.assertFalse(any(value.encode() in file.read_bytes() for value in (token, old.token)),
                                 "Raw session or activation lease found in the ledger")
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

    def test_incomplete_session_cleanup_never_exposes_a_restored_account(self):
        self.ledger.confirm_gateway_activation("demo", 1, self.paid.expires_at, self.now)
        sessions = DeviceSessions(self.ledger, self.clock, 4)
        pairing, recovery = FeedPairing(sessions), DeviceRecovery(sessions)
        handle, token = sessions.issue("demo")
        _, second = sessions.issue("demo")
        grant = pairing.exchange(pairing.issue(token)["code"])
        unused = pairing.issue(second)["code"]
        challenge = recovery.issue_for_verified_account("demo", handle)
        with self.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER keep_session BEFORE DELETE ON sessions_v1
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(ValueError):
            with restored_copy(self.ledger):
                self.fail("Copy with retained session reached the caller")
        with self.ledger.transaction() as db:
            db.execute("DROP TRIGGER keep_session")
        with restored_copy(self.ledger) as clean:
            with clean.transaction() as db:
                for table in ("sessions_v1", "device_recovery_v1", "feed_pairing"):
                    self.assertIsNone(db.execute(f"SELECT 1 FROM {table}").fetchone())
            self.assertFalse(any(item.encode() in Path(clean.path).read_bytes()
                                 for item in (token, second, grant, unused, challenge)))
        self.assertEqual(pairing.resolve(grant).account, "demo")
        self.assertEqual(pairing.resolve(pairing.exchange(unused)).account, "demo")
        recovery.redeem(challenge)
        self.assertIsNone(pairing.resolve(grant))

    def test_abandoned_worker_leases_must_be_invalidated_before_copy_is_exposed(self):
        queue = self.queue()
        claim = queue.claim(self.now)
        sessions = DeviceSessions(self.ledger, self.clock, 2)
        peers = TrialPeerRevocations(sessions)
        recovery = DeviceRecovery(sessions)
        handle, _ = sessions.issue("demo")
        lost = peers.bind_for_trial("demo", handle)
        recovery.redeem(recovery.issue_for_verified_account("demo", handle))

        def interrupted(_):
            raise RuntimeError("Interrupted worker")

        with self.assertRaises(RuntimeError):
            peers.process_next(interrupted, interrupted)
        for table in ("activation_claims", "trial_peer_attempts"):
            with self.ledger.transaction() as db:
                db.execute(f"""CREATE TRIGGER keep_lease BEFORE UPDATE ON {table}
                               BEGIN SELECT RAISE(IGNORE); END""")
            with self.assertRaises(ValueError):
                with restored_copy(self.ledger):
                    self.fail("Copy with a retained worker lease reached the caller")
            with self.ledger.transaction() as db:
                db.execute("DROP TRIGGER keep_lease")
        with restored_copy(self.ledger) as clean:
            self.assertIsNotNone(ActivationQueue(clean).claim(self.now))
            self.assertEqual(TrialPeerRevocations(DeviceSessions(clean, self.clock, 2)).pending(),
                             [lost])
        self.assertEqual(queue.defer(claim, self.now), "deferred")
        self.assertEqual(peers.process_next(interrupted, interrupted), "pending")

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

    def pending_device(self):
        sessions = DeviceSessions(self.ledger, self.clock, 2)
        peers = TrialPeerRevocations(sessions)
        handle, _ = sessions.issue("demo")
        lost = peers.bind_for_trial("demo", handle)
        self.assertEqual(peers.revoke_for_verified_account("demo", handle), "pending")
        return peers, lost

    def test_session_cleanup_must_leave_review_and_device_events_intact(self):
        queue = self.queue()
        queue.defer(queue.claim(self.now), self.now, review=True)
        peers, lost = self.pending_device()
        _, token = peers.sessions.issue("demo")
        # All three damaged results still pass SQLite integrity and foreign
        # key checks. No extra effect is allowed during the cleanup.
        for action in ("DELETE FROM activation_claims",
                       "DELETE FROM trial_peer_revoke_outbox",
                       "UPDATE trial_peer_revoke_outbox SET confirmed=requested"):
            with self.subTest(action=action):
                with self.ledger.transaction() as db:
                    db.execute(f"""CREATE TRIGGER damage_cleanup AFTER DELETE ON sessions_v1
                                   BEGIN {action}; END""")
                try:
                    with self.assertRaises(ValueError):
                        with restored_copy(self.ledger):
                            self.fail("Side effects during the restore went unnoticed")
                finally:
                    with self.ledger.transaction() as db:
                        db.execute("DROP TRIGGER damage_cleanup")
        self.assertEqual(peers.sessions.resolve(token), "demo")
        self.assertEqual(peers.pending(), [lost])
        self.assertIsNone(queue.claim(self.now + timedelta(hours=1)))
        with restored_copy(self.ledger) as restored:
            copy = TrialPeerRevocations(DeviceSessions(restored, self.clock, 2))
            self.assertEqual(copy.pending(), [lost])
            self.assertTrue(ActivationQueue(restored).resume_reviewed("demo", 1))

    def test_lost_attempt_during_logout_cannot_count_as_a_lease_reset(self):
        queue = self.queue()
        queue.claim(self.now)
        sessions = DeviceSessions(self.ledger, self.clock, 2)
        sessions.issue("demo")
        # A deletion here and a missing update later balance each other
        # when only the total number of changes is checked.
        with self.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER lose_attempt AFTER DELETE ON sessions_v1
                          BEGIN DELETE FROM activation_claims; END""")
        with self.assertRaises(ValueError):
            with restored_copy(self.ledger):
                self.fail("An abandoned claim lost its attempt counter")
        self.assertIsNone(queue.claim(self.now))

    def test_refuse_invalid_queue_history_but_keep_valid_retry_delays(self):
        queue = self.queue()
        queue.defer(queue.claim(self.now), self.now)
        peers, lost = self.pending_device()
        self.assertEqual(peers.process_next(lambda _: None, lambda _: None), "pending")
        for sql in ("UPDATE activation_claims SET retry_at='later'",
                    "UPDATE activation_claims SET revision=2",
                    "UPDATE activation_claims SET attempts=0",
                    "UPDATE activation_claims SET blocked=2",
                    "DELETE FROM gateway_bindings",
                    "UPDATE trial_peer_attempts SET available='later'",
                    "UPDATE trial_peer_revoke_outbox SET requested='yesterday'",
                    "UPDATE trial_peer_revoke_outbox SET confirmed=requested"):
            with self.subTest(sql=sql), restored_copy(self.ledger) as broken:
                with broken.transaction() as db:
                    db.execute(sql)
                with self.assertRaises(ValueError):
                    with restored_copy(broken):
                        self.fail("Invalid retry or completion state reached the worker")
        with restored_copy(self.ledger) as restored:
            copy = TrialPeerRevocations(DeviceSessions(restored, self.clock, 2))
            self.assertEqual(copy.pending(), [lost])
            self.assertEqual(copy.process_next(self.fail, self.fail), "pending")
            self.assertIsNone(ActivationQueue(restored).claim(self.now))
        self.assertEqual(peers.pending(), [lost])

    def test_device_confirmation_must_not_predate_the_request(self):
        peers, lost = self.pending_device()
        self.assertEqual(peers.process_next(lambda _: None, lambda peer: PeerObservation(peer, False, 0)),
                         "confirmed")
        with restored_copy(self.ledger) as clean:
            copy = TrialPeerRevocations(DeviceSessions(clean, self.clock, 2))
            self.assertEqual(copy.revoke_for_verified_account("demo", lost.handle), "confirmed")
            self.assertEqual(copy.process_next(self.fail, self.fail), "idle")
            with clean.transaction() as db:
                db.execute("UPDATE trial_peer_revoke_outbox SET confirmed=?",
                           ((self.now - timedelta(microseconds=1)).isoformat(),))
            with self.assertRaises(ValueError):
                with restored_copy(clean):
                    self.fail("A backdated confirmation reached the worker")

    def test_session_cleanup_must_not_hide_a_conflicting_device_owner(self):
        sessions = DeviceSessions(self.ledger, self.clock, 2)
        handle, _ = sessions.issue("demo")
        TrialPeerRevocations(sessions).bind_for_trial("demo", handle)
        with self.ledger.transaction() as db:
            db.execute("UPDATE sessions_v1 SET account='other'")
        with self.assertRaises(ValueError):
            with restored_copy(self.ledger):
                self.fail("Conflicting device reached the restored queue")

    def test_legacy_device_queue_without_attempts_can_be_processed(self):
        peers, lost = self.pending_device()
        with self.ledger.transaction() as db:
            db.execute("DROP TABLE trial_peer_attempts")
        with restored_copy(self.ledger) as restored:
            worker = TrialPeerRevocations(DeviceSessions(restored, self.clock, 2))
            self.assertEqual(worker.pending(), [lost])
            self.assertEqual(worker.process_next(lambda _: None,
                                                lambda peer: PeerObservation(peer, False, 0)),
                             "confirmed")
        self.assertEqual(peers.pending(), [lost])

    def test_a_newer_paid_term_can_supersede_an_old_claim_across_two_restores(self):
        queue = self.queue()
        old = queue.claim(self.now)
        self.ledger.add_order(Order("next", "demo", Plan("plan", 30, 100)))
        event = VerifiedPayment("next-receipt", "next", 100, "RUB", True)
        expected = self.ledger.apply_verified_payment(event, self.now)
        with restored_copy(self.ledger) as first, restored_copy(first) as second:
            worker = ActivationQueue(second)
            self.assertEqual(second.apply_verified_payment(event, self.now), expected)
            with self.assertRaises(ValueError):
                worker.defer(old, self.now)
            self.assertEqual(worker.claim(self.now).revision, 2)
            self.assertIsNone(worker.claim(self.now))
            self.assertEqual(second.pending_jobs(), [("demo", 2, expected.expires_at)])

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
