"""The CI fixture must fail closed before any gateway process starts."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import hy2_local_smoke as trial


class TestGatewayIsolation(unittest.TestCase):
    def test_requires_an_unprivileged_loopback_only_network(self):
        for uid, devices, accepted in (
            (2020, [(1, "lo")], True),
            (0, [(1, "lo")], False),
            (2020, [], False),
            (2020, [(1, "lo"), (2, "eth0")], False),
        ):
            with self.subTest(uid=uid, devices=devices), \
                    patch("os.geteuid", return_value=uid), \
                    patch("socket.if_nameindex", return_value=devices):
                if accepted:
                    trial.require_isolation()
                else:
                    with self.assertRaises(RuntimeError):
                        trial.require_isolation()

    def test_different_binary_rejected_before_starting_any_fixture(self):
        with TemporaryDirectory() as root, patch.object(trial, "Trial") as store, \
                patch("subprocess.Popen") as launch:
            fixture = Path(root) / "not-the-pinned-release"
            fixture.write_bytes(b"synthetic fixture")
            with self.assertRaisesRegex(RuntimeError, "pinned"):
                trial.smoke(fixture)
            launch.assert_not_called()
            store.assert_not_called()
