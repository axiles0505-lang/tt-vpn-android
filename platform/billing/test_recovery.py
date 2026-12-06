import unittest
from datetime import datetime, timedelta, timezone
from recovery import RecoveryChallenges


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.store = RecoveryChallenges()

    def test_single_use(self):
        token = self.store.issue_for_verified_account("account-1", self.now)
        self.assertEqual(self.store.consume(token, self.now), "account-1")
        self.assertIsNone(self.store.consume(token, self.now))

    def test_expiry(self):
        token = self.store.issue_for_verified_account("account-1", self.now)
        self.assertIsNone(self.store.consume(token, self.now + timedelta(minutes=10)))

    def test_new_request_invalidates_old(self):
        old = self.store.issue_for_verified_account("account-1", self.now)
        new = self.store.issue_for_verified_account("account-1", self.now)
        self.assertIsNone(self.store.consume(old, self.now))
        self.assertEqual(self.store.consume(new, self.now), "account-1")

    def test_independent_accounts(self):
        one = self.store.issue_for_verified_account("account-1", self.now)
        two = self.store.issue_for_verified_account("account-2", self.now)
        self.assertEqual(self.store.consume(two, self.now), "account-2")
        self.assertEqual(self.store.consume(one, self.now), "account-1")

    def test_invalid_token(self):
        self.assertIsNone(self.store.consume("bad", self.now))
        self.assertIsNone(self.store.consume("x" * 43, self.now))


if __name__ == "__main__":
    unittest.main()
