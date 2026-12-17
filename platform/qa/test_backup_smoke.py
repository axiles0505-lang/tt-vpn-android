import os
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from backup_smoke import APP, FILE, check_device, password_fields, picker_target, verify_envelope


class BackupChecks(unittest.TestCase):
    @patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "TT_BACKUP_AVD": "tt_smoke"})
    @patch("backup_smoke.adb")
    def test_device_guard(self, adb):
        for answers in (["phone"], ["emulator-5554", "0"], ["emulator-5554", "1", "other"]):
            adb.side_effect = answers
            with self.assertRaises(RuntimeError):
                check_device()
        adb.side_effect = ["emulator-5554", "1", "tt_smoke\nOK"]
        check_device()

    def test_private_dialog_scope(self):
        tree = ET.fromstring(f'''<hierarchy>
            <node package="{APP}" text="Защитить копию"/>
            <node package="{APP}" class="android.widget.EditText" password="true" enabled="true"/>
            <node package="{APP}" class="android.widget.EditText" password="true" enabled="true"/>
        </hierarchy>''')
        self.assertEqual(len(password_fields(tree, True)), 2)
        self.assertIsNone(password_fields(tree, False))
        tree[2].set("password", "false")
        self.assertIsNone(password_fields(tree, True))
        tree.remove(tree[2])
        tree[0].set("text", "Открыть копию")
        self.assertEqual(len(password_fields(tree, False)), 1)

    def test_picker_does_not_accept_other_apps_or_another_filename(self):
        tree = ET.fromstring(f'''<hierarchy>
            <node package="other" text="SAVE" enabled="true" clickable="true"/>
            <node package="com.android.documentsui" text="{FILE}"
              class="android.widget.EditText" enabled="true"/>
        </hierarchy>''')
        self.assertIsNone(picker_target(tree, "save"))
        self.assertIsNone(picker_target(tree, "file"))
        tree[0].set("package", "com.android.documentsui")
        self.assertIs(picker_target(tree, "save"), tree[0])
        tree[1].set("text", "different.ttvpn")
        self.assertIsNone(picker_target(tree, "save"))
        tree[1].set("class", "android.widget.TextView")
        tree[1].set("text", FILE)
        self.assertIs(picker_target(tree, "file"), tree[1])

    def test_envelope_checks(self):
        fixture = b"TTVPN01\n" + bytes(range(64))
        verify_envelope(fixture)
        for data in (fixture[:52], fixture[1:], fixture + b"demo.invalid", fixture + b"TTDemo"):
            with self.assertRaises(RuntimeError):
                verify_envelope(data)
