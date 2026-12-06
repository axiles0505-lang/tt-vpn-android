import json
import unittest
from datetime import datetime, timedelta, timezone
from wsgiref.util import setup_testing_defaults
from renewal import RenewalLedger, Order, Plan, VerifiedPayment
from subscription_api import make_subscription_api


class SubscriptionApiTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.ledger = RenewalLedger()
        self.app = make_subscription_api(
            self.ledger,
            {"test-one": "one", "test-two": "two"}.get,
            lambda: self.now,
        )

    def request(self, token="test-one", path="/v1/me/subscription", method="GET",
                query=""):
        environ = {}
        setup_testing_defaults(environ)
        environ.update(PATH_INFO=path, REQUEST_METHOD=method, QUERY_STRING=query)
        if token is not None:
            environ["HTTP_AUTHORIZATION"] = "Bearer " + token
        response = {}
        def start(status, headers):
            response.update(status=status, headers=dict(headers))
        body = json.loads(b"".join(self.app(environ, start)))
        return response, body

    def pay(self):
        self.ledger.add_order(Order("order-1", "one", Plan("test", 30, 19900)))
        self.ledger.apply_verified_payment(
            VerifiedPayment("pay-1", "order-1", 19900, "RUB", True), self.now)

    def test_requires_authentication(self):
        for token in (None, "", "wrong"):
            response, body = self.request(token=token)
            self.assertTrue(response["status"].startswith("401"))
            self.assertEqual(body["error"], "unauthorized")

    def test_no_subscription_can_renew(self):
        response, body = self.request()
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertEqual(body["state"], "none")
        self.assertTrue(body["can_renew"])

    def test_confirmed_payment_is_pending_not_active(self):
        self.pay()
        _, body = self.request()
        self.assertEqual(body["state"], "pending_activation")
        self.assertEqual(body["expires_at"], (self.now + timedelta(days=30)).isoformat())

    def test_expired_account_can_renew(self):
        self.pay()
        self.now += timedelta(days=30)
        _, body = self.request()
        self.assertEqual(body["state"], "expired")
        self.assertTrue(body["can_renew"])

    def test_account_isolation(self):
        self.pay()
        _, body = self.request(token="test-two", query="account_id=one")
        self.assertEqual(body["state"], "none")
        self.assertIsNone(body["expires_at"])

    def test_no_client_payment_confirmation_route(self):
        response, _ = self.request(method="POST")
        self.assertTrue(response["status"].startswith("405"))
        response, _ = self.request(path="/v1/payment/confirm")
        self.assertTrue(response["status"].startswith("404"))
