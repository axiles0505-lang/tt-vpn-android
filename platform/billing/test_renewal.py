import unittest
from datetime import datetime, timedelta, timezone
from renewal import Order, Plan, RenewalLedger, VerifiedPayment


class RenewalTests(unittest.TestCase):
    def setUp(self):
        self.ledger = RenewalLedger()
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.plan = Plan("test", 30, 19900)
        self.ledger.add_order(Order("order-1", "account-1", self.plan))

    def payment(self, payment_id="pay-1", order="order-1", amount=19900,
                currency="RUB", succeeded=True):
        return VerifiedPayment(payment_id, order, amount, currency, succeeded)

    def test_expired_or_new_account_renewal(self):
        result = self.ledger.apply_verified_payment(self.payment(), self.now)
        self.assertEqual(result.expires_at, self.now + timedelta(days=30))
        self.assertTrue(result.provisioning_pending)

    def test_repeated_confirmation_is_idempotent(self):
        first = self.ledger.apply_verified_payment(self.payment(), self.now)
        again = self.ledger.apply_verified_payment(self.payment(), self.now + timedelta(days=1))
        self.assertEqual(first, again)

    def test_mismatch_and_unconfirmed_are_rejected(self):
        for payment in (self.payment(amount=1), self.payment(currency="USD"),
                        self.payment(succeeded=False), self.payment(order="unknown")):
            with self.assertRaises(ValueError):
                self.ledger.apply_verified_payment(payment, self.now)
        self.assertIsNone(self.ledger.account_state("account-1"))

    def test_second_payment_for_order_requires_reconciliation(self):
        first = self.ledger.apply_verified_payment(self.payment(), self.now)
        with self.assertRaises(ValueError):
            self.ledger.apply_verified_payment(self.payment(payment_id="pay-2"), self.now)
        self.assertEqual(self.ledger.account_state("account-1"), first)

    def test_active_account_extends_existing_expiry(self):
        self.ledger.apply_verified_payment(self.payment(), self.now)
        self.ledger.add_order(Order("order-2", "account-1", self.plan))
        result = self.ledger.apply_verified_payment(
            self.payment(payment_id="pay-2", order="order-2"), self.now + timedelta(days=5))
        self.assertEqual(result.expires_at, self.now + timedelta(days=60))

    def test_expired_account_extends_from_current_time(self):
        self.ledger.apply_verified_payment(self.payment(), self.now)
        later = self.now + timedelta(days=45)
        self.ledger.add_order(Order("order-2", "account-1", self.plan))
        result = self.ledger.apply_verified_payment(
            self.payment(payment_id="pay-2", order="order-2"), later)
        self.assertEqual(result.expires_at, later + timedelta(days=30))

    def test_payment_id_cannot_be_reused_for_another_order(self):
        self.ledger.apply_verified_payment(self.payment(), self.now)
        self.ledger.add_order(Order("order-2", "account-2", self.plan))
        with self.assertRaises(ValueError):
            self.ledger.apply_verified_payment(self.payment(order="order-2"), self.now)
        self.assertIsNone(self.ledger.account_state("account-2"))


if __name__ == "__main__":
    unittest.main()
