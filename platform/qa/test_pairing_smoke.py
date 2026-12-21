"""Verify the Android pairing harness without sending input to a device."""
from contextlib import contextmanager
from secrets import token_urlsafe
import subprocess
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import pairing_smoke as smoke


class PairingChecks(unittest.TestCase):
    def test_require_the_preview_dialog_and_one_masked_field(self):
        root = ET.fromstring(f"""<hierarchy>
            <node package="other" text="Код кабинета"/>
            <node package="{smoke.APP}" class="android.widget.EditText" enabled="true" password="true"/>
            <node package="other" class="android.widget.EditText" enabled="true" password="true"/>
        </hierarchy>""")
        self.assertIsNone(smoke.private_field(root))
        root[0].set("package", smoke.APP)
        self.assertIs(smoke.private_field(root), root[1])
        for flag in ("enabled", "password"):
            root[1].set(flag, "false")
            self.assertIsNone(smoke.private_field(root))
            root[1].set(flag, "true")
        root[2].set("package", smoke.APP)
        self.assertIsNone(smoke.private_field(root))

    def test_private_input_only_uses_standard_input(self):
        value = "TT-" + token_urlsafe(24)
        with patch.object(smoke, "tap") as tap, patch.object(smoke, "tap_node"), \
                patch.object(smoke, "wait_for"), patch.object(smoke.subprocess, "run") as run:
            with self.assertRaises(RuntimeError):
                smoke.enter(value + "\n")
            tap.assert_not_called()
            self.assertEqual(run.call_count, 0)
            smoke.enter(value)
            self.assertEqual(run.call_count, 1)
            args, kwargs = run.call_args
            # Never include the ephemeral input in an assertion message.
            self.assertTrue(args == (["adb", "shell", "-T", "sh"],))
            self.assertTrue(kwargs.pop("input") == "input text " + value + "\n")
            self.assertTrue(value not in repr(kwargs))
            self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)

    def test_an_interrupted_preview_releases_only_the_mapping_it_acquired(self):
        steps = []

        @contextmanager
        def bridge(_):
            steps.append("start")
            try:
                yield
            finally:
                steps.append("stop")

        def record(*args, **kwargs):
            steps.append(args)

        with patch.object(smoke, "device_bridge", bridge), patch.object(smoke, "adb", record):
            with self.assertRaises(TimeoutError), smoke.forward_to_device(None):
                raise TimeoutError()
        self.assertEqual(steps, ["start", ("reverse", "--no-rebind", "tcp:38740", "tcp:38740"),
                                 ("reverse", "--remove", "tcp:38740"), "stop"])
        with patch.object(smoke, "device_bridge", bridge), patch.object(smoke, "adb",
                                                                         side_effect=OSError) as adb:
            with self.assertRaises(OSError), smoke.forward_to_device(None):
                self.fail("An occupied mapping was reused")
            self.assertEqual(adb.call_count, 1)
