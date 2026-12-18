"""No remote, package cache or time delay is required."""
import io
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from fetch_packages import resolve

OFFLINE = ("Git error. Command: git clone --mirror https://fixture.invalid/repo\n"
           "fatal: unable to access repository: Failed to connect to github.com port 443 "
           "after 10 ms: Could not connect to server")


class LockedDependencies(unittest.TestCase):
    def simulate(self, answers, waits, status):
        output = io.StringIO()
        with patch("fetch_packages.subprocess.run") as run, patch("fetch_packages.time.sleep") as sleep, \
                redirect_stdout(output), redirect_stderr(output):
            run.side_effect = [subprocess.CompletedProcess([], code, log) for code, log in answers]
            self.assertEqual(resolve(), status)
        self.assertEqual(run.call_count, len(answers))
        for call in run.call_args_list:
            self.assertEqual(call.args[0], ("flutter", "pub", "get", "--enforce-lockfile"))
            self.assertEqual(call.kwargs["cwd"], Path(__file__).resolve().parents[1])
        self.assertEqual([call.args[0] for call in sleep.call_args_list], waits)
        self.assertNotIn("fixture.invalid", output.getvalue())

    def test_interruption_then_success(self):
        self.simulate([(0, "OK")], [], 0)
        self.simulate([(69, OFFLINE), (0, "OK")], [5], 0)
        self.simulate([(69, "The requested URL returned error: 503"), (0, "OK")], [5], 0)
        self.simulate([(69, "The requested URL returned error: 403")], [], 69)
        self.simulate([(69, OFFLINE), (69, "Could not resolve host"), (0, "OK")], [5, 15], 0)

    def test_retry_limit_returns_the_last_failure(self):
        self.simulate([(69, OFFLINE), (69, OFFLINE), (1, OFFLINE)], [5, 15], 1)

    def test_never_retry_project_trust_or_integrity_errors(self):
        for message in ["version solving failed", "invalid pubspec", "unknown error",
                        "SSL certificate problem", "authentication failed", "checksum mismatch"]:
            with self.subTest(message=message):
                self.simulate([(65, message)], [], 65)
        self.simulate([(69, OFFLINE), (1, OFFLINE + " checksum mismatch")], [5], 1)


if __name__ == "__main__":
    unittest.main()
