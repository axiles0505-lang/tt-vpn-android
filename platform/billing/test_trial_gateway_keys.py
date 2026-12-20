from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import multiprocessing
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
import unittest

from trial_gateway_keys import TrialGatewayKeys


def _interrupt_expiry(path, token, before_commit):
    class Interrupted(TrialGatewayKeys):
        @contextmanager
        def _db(self):
            with super()._db() as db:
                yield db
                if not db.in_transaction or db.execute(
                        "SELECT COUNT(*) FROM device_keys WHERE revoked=1").fetchone() != (1,):
                    raise RuntimeError("Expected one pending expiry")
                if before_commit:
                    os._exit(71)
            # The transaction committed but admit() has not returned yet.
            os._exit(72)

    Interrupted(path).admit(token, 22)


class TestColdGateway(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "keys.db"
        self.keys = TrialGatewayKeys.create(self.path)
        self.peer = "trial-" + secrets.token_urlsafe(24)
        self.token = self.keys.issue(self.peer, 22, 10)

    def test_exact_expiry_and_restart(self):
        self.assertEqual(self.peer, TrialGatewayKeys(self.path).admit(self.token, 21))
        self.assertIsNone(self.keys.admit(self.token, 22))
        self.keys.revoke(self.peer)
        self.keys.revoke(self.peer)
        cold = TrialGatewayKeys(self.path)
        self.assertTrue(cold.revoked(self.peer))
        self.assertIsNone(cold.admit(self.token, 11))
        with self.assertRaises(sqlite3.IntegrityError):
            cold.issue(self.peer, 35, 20)
        with self.assertRaises(FileExistsError):
            TrialGatewayKeys.create(self.path)
        self.assertNotIn(self.token.encode(), self.path.read_bytes())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_committed_expiry_survives_clock_rollback_without_revoking_other_keys(self):
        other = "trial-" + secrets.token_urlsafe(24)
        token = self.keys.issue(other, 28, 10)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.keys.admit(self.token, 22), range(8)))
        self.assertTrue(all(result is None for result in results))
        cold = TrialGatewayKeys(self.path)
        self.assertTrue(cold.revoked(self.peer))
        self.assertIsNone(cold.admit(self.token, 21))
        self.assertTrue(cold.admit(token, 22) == other)
        self.assertFalse(cold.revoked(other))

    def test_skipped_expiry_write_denies_and_retries_with_no_partial_commit(self):
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE writes (attempt INTEGER)")
            db.execute("""CREATE TRIGGER skip_retire BEFORE UPDATE ON device_keys BEGIN
                           INSERT INTO writes VALUES (1);
                           SELECT RAISE(IGNORE); END""")
        self.assertIsNone(self.keys.admit(self.token, 23))
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM writes").fetchone()[0], 0)
            db.execute("DROP TRIGGER skip_retire")
        self.assertFalse(self.keys.revoked(self.peer))
        self.assertIsNone(self.keys.admit(self.token, 24))
        self.assertTrue(TrialGatewayKeys(self.path).revoked(self.peer))

    def test_expiry_scan_rolls_back_a_partially_skipped_batch_and_replays_retirements(self):
        other = "trial-" + secrets.token_urlsafe(24)
        later = "trial-" + secrets.token_urlsafe(24)
        self.keys.issue(other, 21, 10)
        valid = self.keys.issue(later, 23, 10)
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TRIGGER skip_one BEFORE UPDATE ON device_keys
                          WHEN OLD.expiry=21 BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.keys.retire_due(22)
        self.assertFalse(self.keys.revoked(self.peer))
        self.assertFalse(self.keys.revoked(other))
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TRIGGER skip_one")
        self.assertTrue(self.keys.retire_due(22) == {self.peer, other})
        cold = TrialGatewayKeys(self.path)
        self.assertTrue(cold.retire_due(10) == {self.peer, other})
        self.assertIsNone(cold.admit(self.token, 10))
        self.assertTrue(cold.admit(valid, 22) == later)

    def test_expiry_scan_rejects_invalid_time_and_never_recreates_a_missing_store(self):
        for value in (None, True, 23.0, -1, 253402300800, 2**65):
            with self.assertRaises(ValueError):
                self.keys.retire_due(value)
        self.assertFalse(self.keys.revoked(self.peer))
        self.path.unlink()
        with self.assertRaises(sqlite3.OperationalError):
            self.keys.retire_due(22)
        self.assertFalse(self.path.exists())

    def test_invalid_clock_or_unknown_key_cannot_retire_a_valid_credential(self):
        for value in (None, True, 23.0, -1, 253402300800, 2**65):
            self.assertIsNone(self.keys.admit(self.token, value))
        self.assertIsNone(self.keys.admit(secrets.token_urlsafe(32), 30))
        self.assertTrue(self.keys.admit(self.token, 21) == self.peer)
        for expiry in (2**65, 253402300800, False, "22"):
            with self.assertRaises(ValueError):
                self.keys.issue("trial-" + secrets.token_urlsafe(24), expiry, 10)

    def test_unreadable_expiry_is_not_ordered_as_a_future_timestamp(self):
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE device_keys SET expiry='unreadable'")
        self.assertIsNone(self.keys.admit(self.token, 21))

    def test_interrupted_expiry_before_and_after_commit_then_clock_correction(self):
        other = "trial-" + secrets.token_urlsafe(24)
        token = self.keys.issue(other, 28, 10)
        # Retry the same expiry after the first process dies with an open
        # transaction. The second process dies before the HTTP reply.
        for before in (True, False):
            worker = multiprocessing.get_context("spawn").Process(
                target=_interrupt_expiry, args=(self.path, self.token, before))
            worker.start()
            worker.join(10)
            if worker.is_alive():
                worker.kill()
                worker.join()
                self.fail("Expiry worker stalled")
            self.assertEqual(worker.exitcode, 71 if before else 72)
            cold = TrialGatewayKeys(self.path)
            self.assertEqual(cold.revoked(self.peer), not before)
            self.assertTrue(cold.admit(token, 22) == other)
        self.assertIsNone(cold.admit(self.token, 21))

    def test_skipped_issue_never_returns_unstored_credentials(self):
        other = "trial-" + secrets.token_urlsafe(24)
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TRIGGER skip_key BEFORE INSERT ON device_keys
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.keys.issue(other, 28, 12)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM device_keys").fetchone()[0], 1)
            db.execute("DROP TRIGGER skip_key")
        cold = TrialGatewayKeys(self.path)
        self.assertEqual(cold.admit(self.token, 13), self.peer)
        # Compare booleans to keep any credentials out of assertion output.
        self.assertTrue(cold.admit(cold.issue(other, 28, 14), 14) == other)

    def test_missing_or_corrupted_store_denies_without_recreation(self):
        for bad in (None, {}, "", "wrong", "あ"*43, secrets.token_urlsafe(32)):
            self.assertIsNone(self.keys.admit(bad, 12))
        self.path.unlink()
        self.assertIsNone(self.keys.admit(self.token, 12))
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"not a database")
        self.assertIsNone(self.keys.admit(self.token, 12))

    def test_separate_peers_and_missing_readback(self):
        other = "trial-" + secrets.token_urlsafe(24)
        token = self.keys.issue(other, 28, 12)
        self.keys.revoke(self.peer)
        self.assertEqual(self.keys.admit(token, 22), other)
        for action in (self.keys.revoke, self.keys.revoked):
            with self.assertRaises(KeyError):
                action("unknown")
