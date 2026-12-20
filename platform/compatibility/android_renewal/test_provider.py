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
                conn = HTTPSConnection("127.0.0.1", port, context=ctx, timeout=3)
                host = "api64.ipify.org" if path == PROBE_PATH else "127.0.0.1"
                conn.request("GET", path, headers={"Host": host})
                res = conn.getresponse()
                self.assertEqual(res.status, 503 if step == "unavailable" else 200)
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
                    self.assertEqual(data["phase"], step)
                    groups = data["seed"]["subscriptions"]
                    self.assertEqual([g["source"]["autoRefresh"] for g in groups], [False, True, False])
                    self.assertLess(groups[0]["source"]["usage"]["expire"], self.s.terms[0])
                    self.assertEqual(self.s.terms[1] - self.s.terms[0], 60 * 86400)
                else:
                    self.assertEqual(json.loads(res.read())["remarks"], step)
                    self.assertIn(f"expire={self.s.terms[int(path == '/second')]}",
                                  res.getheader("Subscription-Userinfo"))
                conn.close()
            self.s.verify()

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
