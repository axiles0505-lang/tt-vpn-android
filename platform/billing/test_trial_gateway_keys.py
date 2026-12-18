from pathlib import Path
import secrets
import sqlite3
import tempfile
import unittest

from trial_gateway_keys import TrialGatewayKeys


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
