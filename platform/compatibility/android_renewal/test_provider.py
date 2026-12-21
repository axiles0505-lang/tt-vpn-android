from datetime import timedelta
from http.client import HTTPSConnection
from pathlib import Path
import json
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from exercise import check_device, phone
from provider import PROBE_PATH, Scenario, serve


class TestProvider(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = Scenario(self.root)

    def certificates(self):
        cert, key = self.root / "cert.pem", self.root / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", key, "-out", cert], check=True, stderr=subprocess.DEVNULL)
        return cert, key, ssl.create_default_context(cafile=str(cert))

    def test_import_must_disconnect_before_retry_or_snapshot(self):
        for step in ("import_stop", "import_background"):
            self.s.index = self.s.steps.index(("/new", step)) + 1
            with self.assertRaises(ValueError):
                self.s.next_step(self.s.steps[self.s.index][0])

    def test_unfinished_handshake_does_not_block_the_next_client(self):
        cert, key, ctx = self.certificates()
        with serve(self.s, cert, key) as port:
            with socket.create_connection(("127.0.0.1", port), timeout=3):
                conn = HTTPSConnection("127.0.0.1", port, context=ctx, timeout=3)
                try:
                    conn.request("GET", "/fixture", headers={"Host": "127.0.0.1"})
                    with conn.getresponse() as res:
                        self.assertEqual(res.status, 200)
                        self.assertEqual(json.loads(res.read())["phase"], "empty")
                finally:
                    conn.close()

    def test_trial_and_ordered_https_reads(self):
        cert, key, ctx = self.certificates()
        with serve(self.s, cert, key) as port:
            for path, step in self.s.steps:
                if step == "Delta":
                    self.s.retry_ready.set()
                if step == "pending_web":
                    self.s.order()
                if step == "active_web":
                    self.s.activate()
                if step == "returning":
                    self.s.reorder()
                if step.startswith("active_again_"):
                    self.s.activate_next(step.removeprefix("active_again_"))
                conn = HTTPSConnection("127.0.0.1", port, context=ctx, timeout=3)
                host = "api64.ipify.org" if path == PROBE_PATH else "127.0.0.1"
                conn.request("GET", path, headers={"Host": host})
                res = conn.getresponse()
                expected = 503 if step in ("unavailable", "due_auto") else 200
                self.assertEqual(res.status, 403 if step.startswith("pending_") else expected)
                self.assertEqual(res.getheader("Cache-Control"), "no-store")
                self.assertIsNone(res.getheader("Set-Cookie"))
                if step in self.s.started:
                    self.assertTrue(self.s.started[step].wait(2))
                    self.assertTrue(res.read(1))
                    res.close()
                    conn.close()
                    self.assertTrue(self.s.closed[step].wait(2))
                elif path == PROBE_PATH:
                    self.assertEqual(json.loads(res.read()), {"ip": "203.0.113.2"})
                    self.assertIsNone(res.getheader("Subscription-Userinfo"))
                elif path == "/fixture":
                    data = json.loads(res.read())
                    self.assertEqual(set(data), {"phase", "seed", "terms", "renewed"})
                    self.assertEqual(data["phase"], step)
                    groups = data["seed"]["subscriptions"]
                    self.assertEqual([g["source"]["autoRefresh"] for g in groups], [False, True, False])
                    self.assertLess(groups[0]["source"]["usage"]["expire"], self.s.terms[0])
                    self.assertEqual(self.s.terms[1] - self.s.terms[0], 60 * 86400)
                    self.assertGreater(groups[2]["source"]["usage"]["expire"], self.s.terms[1] + 3 * 86400)
                    offset = {"renewed": (89, 90), "returning": (89, 90),
                              "web_only": (179, 90), "both_again": (179, 180), "imported": (179, 180)}
                    expected = [self.s.terms[i] + days * 86400
                                for i, days in enumerate(offset.get(step, ()))]
                    self.assertEqual(data["renewed"], expected)
                elif step.startswith("pending_") or step == "due_auto":
                    self.assertIsNone(res.getheader("Subscription-Userinfo"))
                    self.assertEqual(json.loads(res.read()), {} if step == "due_auto" else {"error": "access_denied"})
                elif step.startswith("active_"):
                    i = int(path == "/second")
                    self.assertEqual(res.getheader("Content-Type"), "text/plain")
                    self.assertEqual(res.getheader("Subscription-Userinfo"), f"expire={self.s.renewed[i]}")
                    self.assertTrue(res.read() == self.s.cabinets[i].expected)
                else:
                    self.assertEqual(json.loads(res.read())["remarks"], step)
                    expiry = self.s.renewed[1] if path == "/new" else self.s.terms[int(path == "/second")]
                    self.assertIn(f"expire={expiry}", res.getheader("Subscription-Userinfo"))
                conn.close()
            self.s.verify()

    def test_retry_after_split_activation_cannot_request_another_group(self):
        self.s.index = self.s.steps.index(("/fixture", "due"))
        with self.assertRaises(RuntimeError):
            self.s.reorder()
        self.s.next_step("/fixture")
        self.s.next_step("/second")
        self.s.order()
        for path in ("/first", "/second", "/fixture"):
            self.s.next_step(path)
        self.s.activate()
        for path in ("/first", "/second", "/fixture"):
            self.s.next_step(path)
        self.s.reorder()
        with self.assertRaises(RuntimeError):
            self.s.reorder()
        self.s.next_step("/fixture")
        self.s.next_step("/second")
        with self.assertRaises(RuntimeError):
            self.s.activate_next("mini")
        self.s.activate_next("web")
        with self.assertRaises(RuntimeError):
            self.s.activate_next("web")
        self.assertEqual(self.s.cabinets[0].feed(False)[0], 200)
        self.assertEqual(self.s.cabinets[1].feed(True)[0], 403)
        self.s.next_step("/first")
        self.s.next_step("/second")
        with self.assertRaises(RuntimeError):
            self.s.activate_next("mini")
        self.s.next_step("/fixture")
        self.s.activate_next("mini")
        for path in ("/first", "/hidden"):
            with self.assertRaises(ValueError):
                self.s.next_step(path)
        self.assertTrue(self.s.failed.is_set())
        self.assertEqual(self.s.next_step("/second"), "active_again_mini")
        for cabinet in self.s.cabinets:
            ledger = cabinet.trial.store.ledger
            with ledger.transaction() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM payments").fetchone(), (4,))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM checkouts_v1").fetchone(), (4,))
            self.assertEqual(ledger.pending_jobs(), [])

    def test_orders_replay_once_and_each_activation_controls_only_its_own_feed(self):
        web, mini = self.s.cabinets
        for cabinet in (web, mini):
            cabinet.advance()
            cabinet.order()
            self.assertEqual(cabinet.feed(True)[0], 403)
            ledger = cabinet.trial.store.ledger
            with ledger.transaction() as db:
                # The two original terms plus one renewal, despite a retry.
                self.assertEqual(db.execute("SELECT COUNT(*) FROM payments").fetchone(), (3,))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM checkouts_v1").fetchone(), (3,))
            self.assertEqual(len(ledger.pending_jobs()), 1)
        first = web.activate()
        self.assertEqual(web.feed(False)[0], 200)
        self.assertEqual(mini.feed(True)[0], 403)
        second = mini.activate()
        self.assertEqual(mini.feed(False)[0], 200)
        self.assertEqual(first - int(web.now.timestamp()), 30 * 86400)
        self.assertEqual(second - int(mini.now.timestamp()), 91 * 86400)
        for cabinet in (web, mini):
            self.assertEqual(cabinet.trial.store.ledger.pending_jobs(), [])

    def test_cannot_read_before_order_or_skip_pending_restart(self):
        with self.assertRaises(RuntimeError):
            self.s.order()
        self.s.index = self.s.steps.index(("/fixture", "due"))
        self.s.next_step("/fixture")
        self.s.next_step("/second")
        with self.assertRaises(ValueError):
            self.s.next_step("/first")
        self.assertTrue(self.s.failed.is_set())
        self.s.order()
        with self.assertRaises(RuntimeError):
            self.s.order()
        self.s.next_step("/first")
        self.s.next_step("/second")
        with self.assertRaises(RuntimeError):
            self.s.activate()
        self.s.next_step("/fixture")
        with self.assertRaises(ValueError):
            self.s.next_step("/first")
        self.s.activate()
        with self.assertRaises(RuntimeError):
            self.s.activate()

    def test_deny_a_swapped_region_or_a_feed_with_an_unexpected_deadline(self):
        web, mini = self.s.cabinets
        web.advance()
        web.order()
        web.activate()
        with patch.object(web.trial, "inventory", return_value=mini.trial.inventory()):
            with self.assertRaises(RuntimeError):
                web.feed(False)
        with patch.object(web, "deadline", web.deadline - timedelta(days=1)):
            with self.assertRaises(RuntimeError):
                web.feed(False)

    def test_device_cannot_call_the_internal_cabinet(self):
        cert, key, ctx = self.certificates()
        with serve(self.s, cert, key) as port:
            for path in ("/sample/session", "/v1/me/store", "/v1/me/checkout", "/v1/me/feed"):
                conn = HTTPSConnection("127.0.0.1", port, context=ctx, timeout=3)
                try:
                    conn.request("GET", path, headers={"Host": "127.0.0.1"})
                    with self.assertRaises(ConnectionError):
                        conn.getresponse()
                finally:
                    conn.close()
            self.assertTrue(self.s.failed.is_set())
            self.assertEqual(self.s.index, 0)

    def test_conflict_requires_an_explicit_retry_before_either_source(self):
        for path in ("/first", "/second"):
            with self.subTest(path=path), TemporaryDirectory() as tmp:
                scenario = Scenario(Path(tmp))
                for given in ("/fixture", "/second", "/fixture", "/first"):
                    step = scenario.next_step(given)
                self.assertEqual(step, "Obsolete")
                with self.assertRaises(ValueError):
                    scenario.next_step(path)
                self.assertTrue(scenario.failed.is_set())

    def test_hidden_source_or_extra_attempt_is_not_ignored(self):
        for path in ("/hidden", "/first", "/second?unexpected=1"):
            with self.assertRaises(ValueError):
                self.s.next_step(path)
        self.assertTrue(self.s.failed.is_set())
        self.assertEqual(self.s.index, 0)
        with self.assertRaises(RuntimeError):
            self.s.verify()

    def test_diagnostic_retry_cannot_overlap_the_first_read(self):
        self.s.index = self.s.steps.index((PROBE_PATH, "probe"))
        self.assertEqual(self.s.next_step(PROBE_PATH), "probe")
        with self.assertRaises(ValueError):
            self.s.next_step(PROBE_PATH)
        self.assertTrue(self.s.failed.is_set())

    def test_reject_real_device_and_preexisting_install(self):
        with patch.dict("os.environ", GITHUB_ACTIONS="true"):
            for replies in (["device"], ["emulator-5554", "0"],
                            ["emulator-5554", "1", "x86_64", "tt_smoke", "installed"]):
                with patch.object(phone, "adb", side_effect=replies), self.assertRaises(RuntimeError):
                    check_device()


if __name__ == "__main__":
    unittest.main()
