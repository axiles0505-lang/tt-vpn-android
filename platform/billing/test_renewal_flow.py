"""Cross-component tests with synthetic payments and simulated panel responses."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from renewal import Order, Plan, VerifiedPayment
from sqlite_ledger import SQLiteLedger
from remnawave_adapter import GatewayBinding, confirm_panel_entitlement
from subscription_api import make_subscription_api
from recovery import RecoveryChallenges


class RenewalFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "flow.db"
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.ledger = SQLiteLedger(self.path)
        self.plan = Plan("synthetic", 30, 19900)
        self.binding = GatewayBinding("account", 42, "tt_demo")
        self.sessions = {"synthetic-session": "account"}
        self.recovery = RecoveryChallenges()

    def status(self, token="synthetic-session"):
        api = make_subscription_api(self.ledger, self.sessions.get, lambda: self.now)
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO="/v1/me/subscription", HTTP_AUTHORIZATION="Bearer " + token)
        return json.loads(b"".join(api(env, lambda status, headers: None)))

    def payment(self, n, when):
        self.ledger.add_order(Order(f"o{n}", "account", self.plan))
        payment = VerifiedPayment(f"p{n}", f"o{n}", 19900, "RUB", True)
        return payment, self.ledger.apply_verified_payment(payment, when)

    def panel_response(self, state):
        return {"response": {"id": 42, "username": "tt_demo", "status": "ACTIVE",
                             "expireAt": state.expires_at.isoformat()}}

    def test_expired_recovery_renewal_outage_restart_activation(self):
        # The account already had a plan which expired yesterday.
        self.payment(1, self.now - timedelta(days=31))
        self.assertEqual(self.status()["state"], "expired")
        self.assertTrue(self.status()["can_renew"])

        # Account recovery is independent of subscription and Telegram.
        token = self.recovery.issue_for_verified_account("account", self.now)
        self.assertEqual(self.recovery.consume(token, self.now), "account")
        self.assertIsNone(self.recovery.consume(token, self.now))
        self.sessions.clear()
        self.sessions["recovered-session"] = "account"
        self.assertEqual(self.status()["error"], "unauthorized")
        self.assertEqual(self.status("recovered-session")["state"], "expired")

        payment, renewed = self.payment(2, self.now)
        self.assertEqual(renewed.expires_at, self.now + timedelta(days=30))
        self.assertEqual(self.status("recovered-session")["state"], "pending_activation")

        def unavailable(_):
            raise TimeoutError("simulated panel outage")

        with self.assertRaises(TimeoutError):
            confirm_panel_entitlement(self.ledger, self.binding, renewed.revision,
                                      self.now, unavailable)

        # The payment and activation job survive a server restart.
        self.ledger = SQLiteLedger(self.path)
        self.assertEqual(self.ledger.pending_jobs(),
                         [("account", renewed.revision, renewed.expires_at)])
        self.assertEqual(self.ledger.apply_verified_payment(payment, self.now), renewed)
        self.assertEqual(self.status("recovered-session")["state"], "pending_activation")

        # Synthetic read-back only: no real panel update or data-plane test.
        confirm_panel_entitlement(self.ledger, self.binding, renewed.revision,
                                  self.now, lambda _: self.panel_response(renewed))
        self.ledger = SQLiteLedger(self.path)
        self.assertEqual(self.ledger.pending_jobs(), [])
        self.assertEqual(self.status("recovered-session")["state"], "active")
        self.assertEqual(self.ledger.account_state("account").expires_at, renewed.expires_at)

        # Expiration remains enforced in the account status, not at a live gateway.
        self.now = renewed.expires_at
        self.assertEqual(self.status("recovered-session")["state"], "expired")
        self.assertTrue(self.status("recovered-session")["can_renew"])
