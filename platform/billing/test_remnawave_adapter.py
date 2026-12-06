import unittest
from datetime import datetime, timezone, timedelta
from renewal import RenewalLedger, Order, Plan, VerifiedPayment
from remnawave_adapter import GatewayBinding, GatewayMismatch, confirm_panel_entitlement


class RemnawaveAdapterTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.ledger = RenewalLedger()
        self.ledger.add_order(Order("o1", "account", Plan("demo", 30, 19900)))
        self.paid = self.ledger.apply_verified_payment(
            VerifiedPayment("p1", "o1", 19900, "RUB", True), self.now)
        self.binding = GatewayBinding("account", 42, "tt_demo")
        self.response = {"id": 42, "username": "tt_demo", "status": "ACTIVE",
                         "expireAt": self.paid.expires_at.isoformat()}

    def confirm(self, response=None):
        def read(path):
            self.assertEqual(path, "/api/users/by-username/tt_demo")
            return {"response": self.response if response is None else response}
        return confirm_panel_entitlement(
            self.ledger, self.binding, self.paid.revision, self.now, read)

    def test_exact_identity_and_expiry(self):
        self.assertFalse(self.confirm().provisioning_pending)

    def test_reject_mismatch(self):
        for changed in ({"id": 43}, {"id": True}, {"username": "other"},
                        {"status": "DISABLED"}, {"expireAt": "bad"},
                        {"expireAt": (self.paid.expires_at + timedelta(days=1)).isoformat()}):
            with self.assertRaises(ValueError):
                self.confirm({**self.response, **changed})
            self.assertTrue(self.ledger.account_state("account").provisioning_pending)

    def test_transport_failure_keeps_pending(self):
        def read(_):
            raise TimeoutError("panel unavailable")
        with self.assertRaises(TimeoutError):
            confirm_panel_entitlement(self.ledger, self.binding, self.paid.revision, self.now, read)
        self.assertTrue(self.ledger.account_state("account").provisioning_pending)

    def test_concurrent_renewal_rejects_stale_response(self):
        def read(_):
            self.ledger.add_order(Order("o2", "account", Plan("demo", 30, 19900)))
            self.ledger.apply_verified_payment(
                VerifiedPayment("p2", "o2", 19900, "RUB", True), self.now)
            return {"response": self.response}
        with self.assertRaises(ValueError):
            confirm_panel_entitlement(self.ledger, self.binding, self.paid.revision, self.now, read)
        self.assertTrue(self.ledger.account_state("account").provisioning_pending)
