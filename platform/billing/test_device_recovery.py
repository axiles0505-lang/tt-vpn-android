"""Closed end-to-end account recovery with fictional sessions and subscriptions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from device_recovery import DeviceRecovery
from device_sessions import DeviceSessions
from feed_pairing import FeedPairing
from sqlite_ledger import SQLiteLedger
from store_demo import ACCOUNT, Trial
from storefront import Buyer


class DeviceRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = datetime(2026, 12, 17, tzinfo=timezone.utc)
        self.path = Path(tmp.name) / "trial.db"
        self.trial = Trial(self.path, lambda: self.now)
        self.sessions = self.trial.sessions
        self.recovery = DeviceRecovery(self.sessions)

    def simulate(self, path, token, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        env = {"SERVER_PORT": "38800", "HTTP_HOST": "127.0.0.1:38800", "REMOTE_ADDR": "127.0.0.1",
               "PATH_INFO": path, "REQUEST_METHOD": "POST" if body is not None else "GET",
               "HTTP_AUTHORIZATION": "Bearer " + token, "CONTENT_TYPE": "application/json",
               "CONTENT_LENGTH": str(len(raw)), "wsgi.input": BytesIO(raw)}
        result = []
        data = b"".join(self.trial(env, lambda status, _: result.append(int(status[:3]))))
        return result[0], data

    def test_paid_subscription_moves_to_new_web_session_and_old_feed_is_revoked(self):
        ticket = self.trial.store.create(Buyer(ACCOUNT), "d30", "r"*20, 0)
        self.trial.begin(ticket)
        self.assertEqual(self.trial.verify(), "confirmed")
        pair = FeedPairing(self.sessions)
        _, keep = self.sessions.issue(ACCOUNT)
        lost_handle, old = self.sessions.issue(ACCOUNT)
        _, other = self.sessions.issue("unrelated-fictional-account")
        token = pair.exchange(pair.issue(old)["code"])
        before_status, before = self.simulate("/v1/me/subscription", old)
        self.assertEqual(before_status, 200)
        self.assertEqual(self.simulate("/v1/me/feed", token)[0], 200)

        code = self.recovery.issue_for_verified_account(ACCOUNT, lost_handle)
        # Reconstruct the stand using the same persisted database.
        reopened = DeviceRecovery(DeviceSessions(SQLiteLedger(self.path), self.trial.clock, 2))
        fresh_handle, fresh = reopened.redeem(code)
        self.assertNotEqual(fresh_handle, lost_handle)
        self.assertEqual(self.simulate("/v1/me/subscription", old)[0], 401)
        self.assertEqual(self.simulate("/v1/me/feed", token)[0], 403)
        after_status, after = self.simulate("/v1/me/subscription", fresh)
        self.assertEqual(after_status, 200)
        self.assertEqual(json.loads(before), json.loads(after))
        self.assertEqual(json.loads(after)["state"], "active")
        status, response = self.simulate("/v1/me/pair", fresh, {})
        self.assertEqual(status, 200)
        fresh_feed = pair.exchange(json.loads(response)["code"])
        status, data = self.simulate("/v1/me/feed", fresh_feed)
        self.assertEqual(status, 200)
        self.assertIn(b".invalid", data)
        self.assertEqual(self.sessions.resolve(keep), ACCOUNT)
        self.assertEqual(self.sessions.resolve(other), "unrelated-fictional-account")
        self.assertEqual(self.trial.store.ledger.pending_jobs(), [])
        with self.assertRaises(PermissionError):
            reopened.redeem(code)

    def test_codes_are_hashed_replaced_expire_and_cannot_target_another_account(self):
        handle, old = self.sessions.issue(ACCOUNT)
        foreign_handle, foreign = self.sessions.issue("other-account")
        with self.assertRaises(PermissionError):
            self.recovery.issue_for_verified_account(ACCOUNT, foreign_handle)
        first = self.recovery.issue_for_verified_account(ACCOUNT, handle)
        latest = self.recovery.issue_for_verified_account(ACCOUNT, handle)
        with self.trial.store.ledger.transaction() as db:
            digest, = db.execute("SELECT digest FROM device_recovery_v1").fetchone()
        self.assertEqual(len(digest), 32)
        self.assertNotEqual(digest, latest.encode())
        with self.assertRaises(PermissionError):
            self.recovery.redeem(first)
        self.now += timedelta(minutes=10)
        for invalid in (latest, "", None):
            with self.assertRaises(PermissionError):
                self.recovery.redeem(invalid)
        self.assertEqual(self.sessions.resolve(old), ACCOUNT)
        self.assertEqual(self.sessions.resolve(foreign), "other-account")

    def test_one_redemption_under_concurrency(self):
        handle, old = self.sessions.issue(ACCOUNT)
        code = self.recovery.issue_for_verified_account(ACCOUNT, handle)

        def redeem(_):
            try:
                return self.recovery.redeem(code)
            except PermissionError:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = [r for r in pool.map(redeem, range(8)) if r is not None]
        self.assertEqual(len(results), 1)
        self.assertIsNone(self.sessions.resolve(old))
        self.assertEqual(self.sessions.resolve(results[0][1]), ACCOUNT)

    def test_storage_failure_leaves_old_session_feed_and_code_intact(self):
        self.trial.begin(self.trial.store.create(Buyer(ACCOUNT), "d30", "s"*20, 0))
        self.assertEqual(self.trial.verify(), "confirmed")
        handle, old = self.sessions.issue(ACCOUNT)
        pair = FeedPairing(self.sessions)
        feed = pair.exchange(pair.issue(old)["code"])
        code = self.recovery.issue_for_verified_account(ACCOUNT, handle)
        with self.trial.store.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER reject_fixture_session BEFORE INSERT ON sessions_v1
                          BEGIN SELECT RAISE(ABORT, 'fixture storage failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.recovery.redeem(code)
        self.assertEqual(self.sessions.resolve(old), ACCOUNT)
        self.assertEqual(pair.resolve(feed), Buyer(ACCOUNT))
        with self.trial.store.ledger.transaction() as db:
            db.execute("DROP TRIGGER reject_fixture_session")
        _, fresh = self.recovery.redeem(code)
        self.assertEqual(self.sessions.resolve(fresh), ACCOUNT)
        self.assertIsNone(pair.resolve(feed))

    def test_skipped_code_rotation_keeps_the_previous_challenge(self):
        handle, old = self.sessions.issue(ACCOUNT)
        code = self.recovery.issue_for_verified_account(ACCOUNT, handle)
        with self.sessions.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER skip_rotation BEFORE UPDATE ON device_recovery_v1
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.recovery.issue_for_verified_account(ACCOUNT, handle)
        self.assertEqual(self.sessions.resolve(old), ACCOUNT)
        _, fresh = self.recovery.redeem(code)
        self.assertIsNone(self.sessions.resolve(old))
        self.assertEqual(self.sessions.resolve(fresh), ACCOUNT)

    def test_recovery_does_not_revive_expired_subscription(self):
        ticket = self.trial.store.create(Buyer(ACCOUNT), "d30", "r"*20, 0)
        self.trial.begin(ticket)
        self.trial.verify()
        self.now += timedelta(days=30)
        handle, _ = self.sessions.issue(ACCOUNT)
        _, fresh = self.recovery.redeem(
            self.recovery.issue_for_verified_account(ACCOUNT, handle))
        status, response = self.simulate("/v1/me/subscription", fresh)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(response)["state"], "expired")
        self.assertEqual(self.simulate("/v1/me/pair", fresh, {})[0], 403)

    def test_recovery_has_no_public_endpoint(self):
        for path in ("/v1/device/recovery", "/v1/me/recover"):
            self.assertEqual(self.simulate(path, "", {"code": "fixture"})[0], 404)
