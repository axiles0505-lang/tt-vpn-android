import unittest
from datetime import datetime, timedelta, timezone
from renewal import RenewalLedger, Order, Plan, VerifiedPayment
from subscription_api import make_subscription_api
from wsgiref.util import setup_testing_defaults
import json


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.ledger = RenewalLedger()
        self.plan = Plan("test", 30, 19900)

    def pay(self, n):
        self.ledger.add_order(Order(f"order-{n}", "account", self.plan))
        return self.ledger.apply_verified_payment(
            VerifiedPayment(f"pay-{n}", f"order-{n}", 19900, "RUB", True), self.now)

    def test_confirmation_idempotent(self):
        paid = self.pay(1)
        activated = self.ledger.confirm_gateway_activation(
            "account", paid.revision, paid.expires_at, self.now)
        self.assertFalse(activated.provisioning_pending)
        self.assertEqual(activated, self.ledger.confirm_gateway_activation(
            "account", paid.revision, paid.expires_at, self.now))
        self.assertEqual(activated.expires_at, paid.expires_at)

    def test_stale_confirmation_after_renewal(self):
        first = self.pay(1)
        second = self.pay(2)
        with self.assertRaises(ValueError):
            self.ledger.confirm_gateway_activation(
                "account", first.revision, first.expires_at, self.now)
        self.assertEqual(second, self.ledger.account_state("account"))

    def test_wrong_expiry_account_or_expired(self):
        paid = self.pay(1)
        for account, expires, now in [
            ("other", paid.expires_at, self.now),
            ("account", paid.expires_at + timedelta(days=1), self.now),
            ("account", paid.expires_at, paid.expires_at),
        ]:
            with self.assertRaises(ValueError):
                self.ledger.confirm_gateway_activation(account, paid.revision, expires, now)
        self.assertTrue(self.ledger.account_state("account").provisioning_pending)

    def test_api_only_reports_active_after_gateway_confirmation(self):
        paid = self.pay(1)
        app = make_subscription_api(self.ledger, {"session": "account"}.get,
                                    lambda: self.now)
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO="/v1/me/subscription", HTTP_AUTHORIZATION="Bearer session")
        def state():
            return json.loads(b"".join(app(env, lambda status, headers: None)))["state"]
        self.assertEqual(state(), "pending_activation")
        self.ledger.confirm_gateway_activation(
            "account", paid.revision, paid.expires_at, self.now)
        self.assertEqual(state(), "active")
