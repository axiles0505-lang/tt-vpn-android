"""Local end-to-end checks. Nothing in this suite opens a network connection."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import patch
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sqlite3
import tempfile
import json
import unittest

from activation_queue import ActivationQueue
from device_sessions import DeviceSessions
from remnawave_adapter import GatewayBinding
from renewal import Order, Plan, VerifiedPayment, RenewalLedger
from sqlite_ledger import SQLiteLedger
from subscription_api import make_subscription_api


class ServiceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "stage.db"
        self.now = datetime(2026, 12, 16, tzinfo=timezone.utc)
        self.clock = lambda: self.now
        self.db = SQLiteLedger(self.path)
        self.sessions = DeviceSessions(self.db, self.clock, max_devices=2)
        self.queue = ActivationQueue(self.db)
        self.binding = GatewayBinding("account", 101, "tt_demo")
        self.queue.bind(self.binding)
        self.api = make_subscription_api(self.db, self.sessions.resolve, self.clock)

    def pay(self, n=1):
        order = Order(f"order{n}", "account", Plan("test", 30, 100))
        self.db.add_order(order)
        return self.db.apply_verified_payment(
            VerifiedPayment(f"test{n}", order.id, 100, "RUB", True), self.now)

    def panel(self, path):
        self.assertEqual(path, "/api/users/by-username/tt_demo")
        return {"response": {"username": "tt_demo", "id": 101, "status": "ACTIVE",
                             "expireAt": self.db.account_state("account").expires_at.isoformat()}}

    def status(self, token):
        output = []
        response = self.api({"REQUEST_METHOD":"GET", "PATH_INFO":"/v1/me/subscription",
                             "HTTP_AUTHORIZATION": "Bearer " + token},
                            lambda status, headers: output.append((status, dict(headers))))
        self.assertEqual(output[0][1]["Cache-Control"], "no-store")
        return json.loads(b"".join(response))

    def test_complete_subscription_cycle(self):
        handle, token = self.sessions.issue("account")
        self.assertEqual(self.status(token)["state"], "none")
        self.pay()
        self.assertEqual(self.status(token)["state"], "pending_activation")
        restarted = ActivationQueue(SQLiteLedger(self.path))
        self.assertEqual(restarted.verify_next(self.panel, self.clock), "confirmed")
        self.assertEqual(self.status(token)["state"], "active")
        self.assertEqual(restarted.verify_next(self.panel, self.clock), "idle")
        self.sessions.revoke("other-account", handle)
        self.assertEqual(self.status(token)["state"], "active")
        self.sessions.revoke("account", handle)
        self.assertEqual(self.status(token)["error"], "unauthorized")
        self.now += timedelta(days=31)
        _, fresh = self.sessions.issue("account")
        self.assertEqual(self.status(fresh)["state"], "expired")
        self.assertTrue(self.status(fresh)["can_renew"])

    def test_expires_and_no_plaintext_session_in_database(self):
        _, token = self.sessions.issue("account")
        self.assertFalse(token.encode() in self.path.read_bytes(), "Session retained in clear text")
        self.assertIsNone(self.sessions.resolve("bad"))
        self.assertEqual(DeviceSessions(SQLiteLedger(self.path), self.clock, 2).resolve(token), "account")
        self.now += timedelta(minutes=15)
        self.assertIsNone(self.sessions.resolve(token))

    def test_concurrent_session_limit(self):
        def attempt(_):
            try:
                self.sessions.issue("account")
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(5) as pool:
            self.assertEqual(sum(pool.map(attempt, range(10))), 2)
        self.now += timedelta(minutes=15)
        self.assertTrue(attempt(0))

    def test_only_one_worker_claims_and_crash_recovers(self):
        self.pay()
        with ThreadPoolExecutor(6) as pool:
            claimed = [c for c in pool.map(self.queue.claim, [self.now]*6) if c]
        self.assertEqual(len(claimed), 1)
        self.now += timedelta(seconds=90)
        restarted = ActivationQueue(SQLiteLedger(self.path))
        self.assertIsNotNone(restarted.claim(self.now))
        with self.assertRaises(ValueError):
            self.queue.defer(claimed[0], self.now)

    def test_activation_lease_is_not_stored_in_clear_or_replayable_from_storage(self):
        self.pay()
        claim = self.queue.claim(self.now)
        self.assertFalse(claim.token in repr(claim))
        self.assertFalse(any(claim.token.encode() in f.read_bytes()
                             for f in self.path.parent.glob(self.path.name + "*")))
        with self.db.transaction() as db:
            stored, = db.execute("SELECT token FROM activation_claims").fetchone()
        with self.assertRaises(ValueError):
            self.queue.defer(replace(claim, token=stored), self.now)
        reopened = ActivationQueue(SQLiteLedger(self.path))
        self.assertEqual(reopened.defer(claim, self.now), "deferred")

    def test_legacy_activation_lease_survives_digest_migration_without_a_second_worker(self):
        self.pay()
        claim = self.queue.claim(self.now)
        with self.db.transaction() as db:
            db.execute("UPDATE activation_claims SET token=?", (claim.token,))
        for _ in range(2):
            reopened = ActivationQueue(SQLiteLedger(self.path))
            self.assertIsNone(reopened.claim(self.now))
            with self.db.transaction() as db:
                stored, = db.execute("SELECT token FROM activation_claims").fetchone()
            self.assertFalse(stored == claim.token)
        self.assertEqual(reopened.defer(claim, self.now), "deferred")

    def test_ignored_job_deletion_cannot_report_success_after_panel_readback(self):
        original = self.pay()
        with self.db.transaction() as db:
            db.execute("""CREATE TRIGGER keep_job BEFORE DELETE ON outbox
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.queue.verify_next(self.panel, self.clock)
        self.assertEqual(self.db.account_state("account"), original)
        self.assertEqual(self.db.pending_jobs(), [("account", 1, original.expires_at)])
        with self.db.transaction() as db:
            db.execute("DROP TRIGGER keep_job")
        self.now += timedelta(seconds=90)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")
        self.assertEqual(self.db.pending_jobs(), [])

    def test_skipped_lease_or_hold_does_not_authorize_or_release_a_worker(self):
        original = self.pay()
        with self.db.transaction() as db:
            db.execute("""CREATE TRIGGER skip_lease BEFORE INSERT ON activation_claims
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.queue.verify_next(lambda _: self.fail("Panel read without lease"), self.clock)
        with self.db.transaction() as db:
            db.execute("DROP TRIGGER skip_lease")
            db.execute("""CREATE TRIGGER skip_hold BEFORE UPDATE ON activation_claims
                          BEGIN SELECT RAISE(IGNORE); END""")
        claim = self.queue.claim(self.now)
        with self.assertRaises(sqlite3.IntegrityError):
            self.queue.defer(claim, self.now, review=True)
        self.assertIsNone(self.queue.claim(self.now))
        self.assertEqual(self.db.account_state("account"), original)
        with self.db.transaction() as db:
            db.execute("DROP TRIGGER skip_hold")
        self.assertEqual(self.queue.defer(claim, self.now, review=True), "review")

    def test_timeout_backoff_and_retry(self):
        self.pay()
        def timeout(path):
            raise TimeoutError("synthetic transport failure")
        self.assertEqual(self.queue.verify_next(timeout, self.clock), "deferred")
        self.assertIsNone(self.queue.claim(self.now))
        self.now += timedelta(seconds=15)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")

    def test_eighth_timeout_reports_review_and_persists_the_hold(self):
        original = self.pay()

        def unavailable(_):
            raise TimeoutError("synthetic transport failure")

        for delay in (15, 30, 60, 120, 240, 480, 960):
            self.assertEqual(self.queue.verify_next(unavailable, self.clock), "deferred")
            self.now += timedelta(seconds=delay - 1)
            self.assertIsNone(self.queue.claim(self.now))
            self.now += timedelta(seconds=1)
        self.assertEqual(self.queue.verify_next(unavailable, self.clock), "review")
        self.now += timedelta(days=1)
        restarted = ActivationQueue(SQLiteLedger(self.path))
        self.assertEqual(restarted.verify_next(self.panel, self.clock), "idle")
        self.assertEqual(self.db.account_state("account"), original)
        self.assertTrue(restarted.resume_reviewed("account", original.revision))
        self.assertFalse(restarted.resume_reviewed("account", original.revision))
        self.assertEqual(restarted.verify_next(self.panel, self.clock), "confirmed")
        self.assertEqual(self.db.account_state("account").expires_at, original.expires_at)

    def test_deferred_job_has_no_active_worker_until_reclaimed(self):
        original = self.pay()
        claim = self.queue.claim(self.now)
        self.queue.defer(claim, self.now)
        for inactive in (claim, replace(claim, token="")):
            with self.assertRaises(ValueError):
                self.queue.defer(inactive, self.now, review=True)
        self.assertEqual(self.db.account_state("account"), original)
        self.now += timedelta(seconds=15)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")

    def test_confirmation_rollback_recovers_without_extending_twice(self):
        original = self.pay()
        # Simulate the failure between marking the account active and
        # clearing the matching job, only in this test's temporary file.
        with self.db.transaction() as db:
            db.execute("""CREATE TRIGGER interrupt_confirmation BEFORE DELETE ON outbox
                          BEGIN SELECT RAISE(ABORT, 'synthetic write failure'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "synthetic write failure"):
            self.queue.verify_next(self.panel, self.clock)
        reopened = SQLiteLedger(self.path)
        self.assertEqual(reopened.account_state("account"), original)
        self.assertEqual(reopened.pending_jobs(), [("account", 1, original.expires_at)])
        with reopened.transaction() as db:
            db.execute("DROP TRIGGER interrupt_confirmation")
        queue = ActivationQueue(reopened)
        self.assertEqual(queue.verify_next(self.panel, self.clock), "idle")
        self.now += timedelta(seconds=90)
        self.assertEqual(queue.verify_next(self.panel, self.clock), "confirmed")
        replay = VerifiedPayment("test1", "order1", 100, "RUB", True)
        self.assertEqual(reopened.apply_verified_payment(replay, self.now),
                         replace(original, provisioning_pending=False))
        self.assertEqual(reopened.pending_jobs(), [])

    def test_invalid_revision_cannot_resume_manual_review(self):
        self.pay()
        self.queue.defer(self.queue.claim(self.now), self.now, review=True)
        for value in (True, 1.0, "1", None, 2**64):
            self.assertFalse(self.queue.resume_reviewed("account", value))
        self.assertIsNone(self.queue.claim(self.now))
        self.assertTrue(self.queue.resume_reviewed("account", 1))

    def test_old_review_cannot_block_or_resume_a_newer_renewal(self):
        self.pay()
        self.queue.defer(self.queue.claim(self.now), self.now, review=True)
        latest = self.pay(2)
        self.assertFalse(self.queue.resume_reviewed("account", 1))
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")
        self.assertEqual(self.db.account_state("account"),
                         replace(latest, provisioning_pending=False))

    def test_renewal_while_reading_panel_cannot_clear_a_newer_job(self):
        self.pay()
        def race(path):
            old = self.panel(path)
            self.pay(2)
            return old
        self.assertEqual(self.queue.verify_next(race, self.clock), "superseded")
        self.assertEqual(self.db.pending_jobs()[0][1], 2)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")

    @contextmanager
    def advance_at_next_lock(self, delay):
        # Move the synthetic clock between requesting the transaction and
        # obtaining the SQLite write lock. No sleeps or time-sensitive races.
        transaction = self.db.transaction

        @contextmanager
        def delayed():
            with transaction() as db:
                self.now += delay.pop() if delay else timedelta()
                yield db

        with patch.object(self.db, "transaction", delayed):
            yield

    def test_paid_term_ends_while_waiting_for_initial_claim(self):
        paid = self.pay()
        self.now = paid.expires_at - timedelta(seconds=1)
        with self.advance_at_next_lock([timedelta(seconds=1)]):
            result = self.queue.verify_next(lambda _: self.fail("Read after expiry"), self.clock)
        self.assertEqual(result, "idle")
        self.assertEqual(self.db.account_state("account"), paid)
        with self.db.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM activation_claims").fetchone(), (0,))

    def test_lease_expires_waiting_for_the_preflight_read(self):
        paid = self.pay()
        # The first transaction takes the claim, the second checks it before I/O.
        with self.advance_at_next_lock([timedelta(seconds=90), timedelta()]):
            result = self.queue.verify_next(lambda _: self.fail("Panel read after lease"), self.clock)
        self.assertEqual(result, "superseded")
        self.assertEqual(self.db.account_state("account"), paid)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")

    def test_lease_boundary_during_sqlite_wait(self):
        for result in ("matching", "offline", "mismatch"):
            with self.subTest(result=result):
                paid = self.pay({"matching": 1, "offline": 2, "mismatch": 3}[result])
                delay = []

                def panel(path):
                    response = self.panel(path)
                    self.now += timedelta(seconds=89)
                    delay.append(timedelta(seconds=1))
                    if result == "offline":
                        raise TimeoutError("synthetic transport failure")
                    if result == "mismatch":
                        response["response"]["id"] = 102
                    return response

                with self.advance_at_next_lock(delay):
                    self.assertEqual(self.queue.verify_next(panel, self.clock), "superseded")
                self.assertEqual(self.db.account_state("account"), paid)
                self.assertEqual(self.db.pending_jobs(), [("account", paid.revision, paid.expires_at)])
                restarted = ActivationQueue(SQLiteLedger(self.path))
                self.assertEqual(restarted.verify_next(self.panel, self.clock), "confirmed")
                self.assertEqual(self.db.account_state("account"),
                                 replace(paid, provisioning_pending=False))
                self.assertEqual(restarted.verify_next(self.panel, self.clock), "idle")

    def test_term_ends_during_confirmation_lock_but_lease_is_still_valid(self):
        paid = self.pay()
        self.now = paid.expires_at - timedelta(seconds=2)
        delay = []

        def panel(path):
            response = self.panel(path)
            delay.append(timedelta(seconds=2))
            return response

        with self.advance_at_next_lock(delay):
            self.assertEqual(self.queue.verify_next(panel, self.clock), "superseded")
        self.assertEqual(self.db.account_state("account"), paid)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "idle")
        renewal = self.pay(2)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")
        self.assertEqual(self.db.account_state("account").expires_at, renewal.expires_at)

    def test_confirmation_just_before_lease_expiry_still_works(self):
        self.pay()
        delay = []

        def panel(path):
            response = self.panel(path)
            self.now += timedelta(seconds=89)
            delay.append(timedelta(microseconds=999999))
            return response

        with self.advance_at_next_lock(delay):
            self.assertEqual(self.queue.verify_next(panel, self.clock), "confirmed")
        self.assertFalse(self.db.account_state("account").provisioning_pending)

    def test_no_disposition_for_frozen_or_backdated_activation(self):
        for case in ("frozen", "backdated"):
            for response in ("matching", "offline", "mismatch"):
                with self.subTest(case=case, response=response):
                    self._check_expired_worker(case, response)

    def _check_expired_worker(self, case, response):
        start = self.now
        paid = self.pay(int(start.timestamp()))
        deadline = start + timedelta(seconds=90)
        with patch("activation_queue.monotonic_ns", return_value=100) as tick:
            def panel(path):
                reply = self.panel(path)
                if case == "frozen":
                    tick.return_value += 90_000_000_000
                else:
                    self.now -= timedelta(microseconds=1)
                if response == "offline":
                    raise TimeoutError("synthetic transport failure")
                if response == "mismatch":
                    reply["response"]["id"] = 102
                return reply

            result = self.queue.verify_next(panel, self.clock)
        # A late worker cannot reschedule, put the user on hold or report
        # activation. The original, bounded SQLite lease stays intact.
        self.now = deadline
        self.assertEqual(result, "superseded")
        self.assertEqual(self.db.account_state("account"), paid)
        with self.db.transaction() as db:
            self.assertEqual(db.execute("""SELECT retry_at, attempts, blocked,
                token<>'' FROM activation_claims WHERE account='account'""").fetchone(),
                             (deadline.isoformat(), 1, 0, 1))
        restarted = ActivationQueue(SQLiteLedger(self.path))
        self.assertEqual(restarted.verify_next(self.panel, self.clock), "confirmed")
        self.assertEqual(self.db.account_state("account"),
                         replace(paid, provisioning_pending=False))
        self.assertEqual(restarted.verify_next(self.panel, self.clock), "idle")

    def test_frozen_clock_cannot_extend_a_shorter_paid_term(self):
        paid = self.pay()
        self.now = paid.expires_at - timedelta(seconds=2)
        with patch("activation_queue.monotonic_ns", return_value=0) as tick:
            def panel(path):
                tick.return_value = 2_000_000_000
                return self.panel(path)

            self.assertEqual(self.queue.verify_next(panel, self.clock), "superseded")
        self.assertEqual(self.db.account_state("account"), paid)
        self.now = paid.expires_at
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "idle")

    def test_frozen_utc_during_preflight_cannot_start_a_late_read(self):
        paid = self.pay()
        with patch("activation_queue.monotonic_ns", side_effect=[0, 90_000_000_000]):
            result = self.queue.verify_next(lambda _: self.fail("Panel read after lease"), self.clock)
        self.assertEqual(result, "superseded")
        self.assertEqual(self.db.account_state("account"), paid)

    def test_last_nanosecond_of_the_lease_is_still_valid(self):
        self.pay()
        with patch("activation_queue.monotonic_ns", return_value=0) as tick:
            def panel(path):
                tick.return_value = 89_999_999_999
                return self.panel(path)

            self.assertEqual(self.queue.verify_next(panel, self.clock), "confirmed")

    def test_corrected_clock_cannot_turn_a_rejected_reply_into_a_hold(self):
        paid = self.pay()
        start = self.now
        delay = []

        def panel(path):
            # Only the confirmation transaction sees the clock go backwards.
            delay.append(-timedelta(seconds=1))
            return self.panel(path)

        def clock():
            observed = self.now
            self.now = start
            return observed

        with self.advance_at_next_lock(delay):
            self.assertEqual(self.queue.verify_next(panel, clock), "superseded")
        self.assertEqual(self.db.account_state("account"), paid)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "idle")
        self.now += timedelta(seconds=90)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")

    def test_slow_read_cannot_outlive_lease(self):
        self.pay()
        def slow(path):
            self.now += timedelta(seconds=95)
            return self.panel(path)
        self.assertEqual(self.queue.verify_next(slow, self.clock), "superseded")
        self.assertTrue(self.db.account_state("account").provisioning_pending)
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")

    def test_identity_conflict_requires_review(self):
        self.pay()
        self.queue.bind(self.binding)
        for binding in [GatewayBinding("other", 101, "other"),
                        GatewayBinding("other", 104, "TT_DEMO"),
                        GatewayBinding("account", 104, "renamed")]:
            with self.assertRaises(ValueError):
                self.queue.bind(binding)
        def wrong(path):
            result = self.panel(path)
            result["response"]["id"] = 102
            return result
        self.assertEqual(self.queue.verify_next(wrong, self.clock), "review")
        self.now += timedelta(hours=5)
        self.assertIsNone(self.queue.claim(self.now))
        self.assertFalse(self.queue.resume_reviewed("account", 999))
        self.assertTrue(self.queue.resume_reviewed("account", 1))
        self.assertEqual(self.queue.verify_next(self.panel, self.clock), "confirmed")

    def test_expired_job_is_never_delivered(self):
        self.pay()
        self.now += timedelta(days=30)
        self.assertIsNone(self.queue.claim(self.now))

    def test_receipt_requires_strict_types_in_both_ledgers(self):
        for ledger in (self.db, RenewalLedger()):
            with self.assertRaises(ValueError):
                ledger.add_order(Order("invalid", "account", Plan("test", 30, True)))
            ledger.add_order(Order("one", "account", Plan("test", 30, 1)))
            for amount, status in [(True, True), (1.0, True), (1, "false"), (1, 1)]:
                with self.assertRaises(ValueError):
                    ledger.apply_verified_payment(
                        VerifiedPayment("demo", "one", amount, "RUB", status), self.now)
            self.assertIsNone(ledger.account_state("account"))

    def test_parallel_replay_grants_only_one_term(self):
        self.db.add_order(Order("one", "account", Plan("test", 30, 100)))
        receipt = VerifiedPayment("receipt", "one", 100, "RUB", True)
        with ThreadPoolExecutor(5) as pool:
            states = list(pool.map(lambda _: self.db.apply_verified_payment(receipt, self.now), range(12)))
        self.assertEqual(len(set(states)), 1)
        self.assertEqual(states[0].revision, 1)
        self.assertEqual(states[0].expires_at, self.now + timedelta(days=30))
        self.assertEqual(len(self.db.pending_jobs()), 1)
