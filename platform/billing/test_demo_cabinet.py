import json
import unittest
from wsgiref.util import setup_testing_defaults
from demo_cabinet import make_demo_cabinet


class DemoCabinetTests(unittest.TestCase):
    def setUp(self):
        self.app = make_demo_cabinet("synthetic-test")

    def get(self, path, token=None, method="GET"):
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO=path, REQUEST_METHOD=method)
        if token:
            env["HTTP_AUTHORIZATION"] = "Bearer " + token
        result = {}
        def start(status, headers):
            result.update(status=status, headers=dict(headers))
        data = b"".join(self.app(env, start))
        return result, data

    def test_assets_and_csp(self):
        for path in ("/", "/assets/cabinet.css", "/assets/cabinet.js", "/assets/tt-brand.webp"):
            response, data = self.get(path)
            self.assertEqual(response["status"], "200 OK")
            self.assertIn("Content-Security-Policy", response["headers"])
            self.assertTrue(data)
            self.assertNotIn(b"synthetic-test", data)

    def test_expired_demo_can_renew_without_telegram(self):
        response, data = self.get("/v1/me/subscription", "synthetic-test")
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(json.loads(data)["state"], "expired")
        self.assertTrue(json.loads(data)["can_renew"])

    def test_unauthorized(self):
        for token in (None, "wrong"):
            response, _ = self.get("/v1/me/subscription", token)
            self.assertTrue(response["status"].startswith("401"))

    def test_no_payment_or_filesystem_routes(self):
        for path in ("/v1/payment/confirm", "/assets/../renewal.py"):
            response, _ = self.get(path)
            self.assertTrue(response["status"].startswith("404"))
        response, _ = self.get("/", method="POST")
        self.assertTrue(response["status"].startswith("405"))
