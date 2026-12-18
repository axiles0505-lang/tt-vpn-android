import os
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from backup_smoke import (APP, FILE, check_device, confirmed_action, favorite_button, password_fields,
                          picker_target, restored_home, verify_envelope)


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

    def test_preview_confirmation_must_not_select_heading_or_settings(self):
        tree = ET.fromstring(f'''<hierarchy>
            <node package="{APP}" text="Восстановить копию?" clickable="true" enabled="true"/>
            <node package="{APP}" content-desc="Восстановить" clickable="true" enabled="true"/>
        </hierarchy>''')
        self.assertIsNone(confirmed_action(tree, "Восстановить"))
        summary = ET.SubElement(tree, "node", package=APP, text="Новых серверов 1, подписок 0.")
        self.assertIsNone(confirmed_action(tree, "Восстановить"))
        summary.set("text", "Новых серверов 1, подписок 0. Уже в библиотеке — 0. Новых отметок в избранном — 1.")
        self.assertIsNone(confirmed_action(tree, "Восстановить", existing=True))
        self.assertIs(confirmed_action(tree, "Восстановить"), tree[1])
        tree[1].set("enabled", "false")
        self.assertIsNone(confirmed_action(tree, "Восстановить"))

    def test_restored_screen_requires_the_actual_server_and_disconnected_state(self):
        tree = ET.fromstring(f'''<hierarchy>
            <node package="{APP}" text="Копия восстановлена"/>
            <node package="{APP}" text="VPN отключён"/>
            <node package="{APP}" text="Все серверы · 1"/>
        </hierarchy>''')
        self.assertIsNone(restored_home(tree))
        ET.SubElement(tree, "node", package=APP, text="TTDemo")
        self.assertTrue(restored_home(tree))
        tree[2].set("text", "Все серверы · 10")
        self.assertIsNone(restored_home(tree))
        tree[2].set("text", "Все серверы · 1")
        tree[1].set("text", "VPN подключён")
        self.assertIsNone(restored_home(tree))

    def test_preview_counts_when_only_a_favorite_is_new(self):
        tree = ET.fromstring(f'''<hierarchy>
            <node package="{APP}" text="Новых серверов 0, подписок 0. Уже в библиотеке — 1. Новых отметок в избранном — 1."/>
            <node package="{APP}" text="Восстановить" clickable="true" enabled="true"/>
        </hierarchy>''')
        self.assertIsNone(confirmed_action(tree, "Восстановить"))
        self.assertIs(confirmed_action(tree, "Восстановить", existing=True), tree[1])
        tree[0].set("text", tree[0].get("text")[:-2] + "10.")
        self.assertIsNone(confirmed_action(tree, "Восстановить", existing=True))

    def test_favorite_button_requires_an_unambiguous_enabled_action_and_idle_home(self):
        tree = ET.fromstring(f'''<hierarchy>
            <node package="{APP}" text="VPN отключён"/>
            <node package="{APP}" text="Все серверы · 1"/>
            <node package="{APP}" text="TTDemo"/>
            <node package="{APP}" content-desc="В избранное" clickable="true" enabled="true"/>
        </hierarchy>''')
        self.assertIs(favorite_button(tree, False), tree[3])
        self.assertIsNone(favorite_button(tree, True))
        tree[3].set("content-desc", "Убрать из избранного")
        self.assertIs(favorite_button(tree, True), tree[3])
        for attr, value in (("package", "other"), ("enabled", "false"), ("clickable", "false")):
            before = tree[3].get(attr)
            tree[3].set(attr, value)
            self.assertIsNone(favorite_button(tree, True))
            tree[3].set(attr, before)
        tree[0].set("text", "VPN подключён")
        self.assertIsNone(favorite_button(tree, True))
        tree[0].set("text", "VPN отключён")
        ET.SubElement(tree, "node", **tree[3].attrib)
        self.assertIsNone(favorite_button(tree, True))
