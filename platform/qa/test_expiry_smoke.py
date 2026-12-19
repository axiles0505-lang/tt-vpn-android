from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from expiry_smoke import (APP, SOON, EXPIRED, approve_source_only, build_fixture,
                          exercise, warning_visible)


class ExpiryGuards(unittest.TestCase):
    def test_refuse_non_test_devices_before_launch_or_transfer(self):
        with patch("expiry_smoke.check_device", side_effect=RuntimeError), \
                patch("expiry_smoke.adb") as adb:
            with self.assertRaises(RuntimeError):
                exercise()
            adb.assert_not_called()

    def test_must_match_only_one_warning_and_the_fixture_in_the_preview(self):
        root = ET.fromstring(f"""<hierarchy>
            <node package="{APP}" text="Deadline QA"/>
            <node package="{APP}" content-desc="{SOON}"/>
            <node package="other" text="{EXPIRED}"/>
            </hierarchy>""")
        self.assertTrue(warning_visible(root, SOON))
        self.assertIsNone(warning_visible(root, EXPIRED))
        root[2].set("package", APP)
        self.assertIsNone(warning_visible(root, EXPIRED))
        self.assertIsNone(warning_visible(root, SOON))
        root.remove(root[1])
        self.assertTrue(warning_visible(root, EXPIRED))
        root[0].set("package", "other")
        self.assertIsNone(warning_visible(root, EXPIRED))

    def test_no_other_restore_can_be_approved(self):
        root = ET.fromstring(f"""<hierarchy>
            <node package="{APP}" text="Новых серверов 0, подписок 1. Уже в библиотеке — 0. Новых отметок в избранном — 0."/>
            <node package="{APP}" content-desc="Восстановить" enabled="true" clickable="true"/>
            </hierarchy>""")
        self.assertIs(approve_source_only(root), root[1])
        original = root[0].get("text")
        for field in ("серверов 0", "подписок 1", "библиотеке — 0", "избранном — 0"):
            root[0].set("text", original.replace(field, field[:-1] + "2"))
            self.assertIsNone(approve_source_only(root))

    def test_fixture_round_trip_uses_the_app_cipher(self):
        with TemporaryDirectory() as directory:
            path = build_fixture(directory, 1800000000)
            self.assertTrue(path.read_bytes().startswith(b"TTVPN01\n"))
