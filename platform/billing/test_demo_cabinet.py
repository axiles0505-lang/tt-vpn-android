from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults
import demo_cabinet
from demo_cabinet import make_demo_cabinet


class DemoCabinetTests(unittest.TestCase):
    def setUp(self):
        self.app = make_demo_cabinet("synthetic-test")

    def get(self, path, token=None, method="GET", **extra):
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO=path, REQUEST_METHOD=method, REMOTE_ADDR="127.0.0.1",
                   HTTP_HOST="127.0.0.1:8080", SERVER_PORT="8080")
        env.update(extra)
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

    def test_preview_reads_only_the_local_fixture_without_a_browser_secret(self):
        headers = {"HTTP_X_TT_DEMO": "read-only"}
        path = "/sample/subscription"
        # A caller configuring bearer authentication cannot use the sample path.
        self.assertEqual(self.get(path, **headers)[0]["status"], "404 Not Found")
        self.app = make_demo_cabinet()
        response, data = self.get(path, **headers)
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertEqual(json.loads(data)["state"], "expired")
        self.assertEqual(set(json.loads(data)), {"state", "schema_version", "expires_at",
                                                "can_renew", "server_time"})
        for token in (None, "invalid"):
            self.assertTrue(self.get("/v1/me/subscription", token, **headers)[0]["status"].startswith("401"))
        for extra in ({"HTTP_X_TT_DEMO": ""}, {"QUERY_STRING": "extra=1"},
                      {"HTTP_HOST": "other.invalid:8080"}, {"REMOTE_ADDR": "192.0.2.1"},
                      {"HTTP_ORIGIN": "https://other.invalid"}, {"HTTP_X_FORWARDED_FOR": "127.0.0.1"},
                      {"HTTP_SEC_FETCH_SITE": "cross-site"}, {"HTTP_AUTHORIZATION": "invalid"}):
            with self.subTest(field=next(iter(extra))):
                result, _ = self.get(path, **{**headers, **extra})
                self.assertEqual(result["status"], "403 Forbidden")
        self.assertTrue(self.get(path, method="POST", **headers)[0]["status"].startswith("405"))
        self.assertNotIn(b"<input", self.get("/")[1])
        self.assertNotIn(b"Bearer", self.get("/assets/cabinet.js")[1])

    def test_server_only_prints_its_local_address_and_suppresses_request_logs(self):
        capture = StringIO()
        with patch.object(demo_cabinet, "make_server") as server, \
                redirect_stdout(capture), redirect_stderr(capture):
            demo_cabinet.serve_demo()
            handler = server.call_args.kwargs["handler_class"]
            handler.log_message(None, "%s", "test request")
        # Do not echo captured text into an assertion report.
        self.assertTrue(capture.getvalue().strip() == "http://127.0.0.1:8080")

    def test_no_payment_or_filesystem_routes(self):
        for path in ("/v1/payment/confirm", "/assets/../renewal.py"):
            response, _ = self.get(path)
            self.assertTrue(response["status"].startswith("404"))
        response, _ = self.get("/", method="POST")
        self.assertTrue(response["status"].startswith("405"))
