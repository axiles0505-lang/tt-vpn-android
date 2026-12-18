import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from removal_smoke import APP, confirmation, exercise, expected_home, import_demo
from backup_smoke import picker_target


class RemovalGuards(unittest.TestCase):
    def test_requires_the_disposable_preview_before_any_action(self):
        with patch("removal_smoke.check_device", side_effect=RuntimeError), \
                patch("removal_smoke.wait_for") as wait:
            with self.assertRaises(RuntimeError):
                exercise()
            with self.assertRaises(RuntimeError):
                import_demo()
            wait.assert_not_called()

    def test_exact_filename_for_the_document_picker(self):
        name = "TT-VPN-Demo-Servers.json"
        root = ET.fromstring(f"""<hierarchy>
            <node package="com.android.documentsui" enabled="true" text="TT-VPN.ttvpn"/>
            <node package="other" enabled="true" text="{name}"/>
            <node package="com.android.documentsui" enabled="true" text="{name}.txt"/>
            <node package="com.android.documentsui" enabled="true" text="{name}"/>
        </hierarchy>""")
        self.assertIs(picker_target(root, "file"), root[0])
        self.assertIs(picker_target(root, "file", name), root[3])

    def test_count_is_exact_and_requires_the_offline_fixture(self):
        root = ET.fromstring(f"""<hierarchy>
            <node package="{APP}" text="Все серверы · 30"/>
            <node package="{APP}" text="TTDemo"/>
            <node package="{APP}" text="VPN отключён"/>
        </hierarchy>""")
        self.assertIsNone(expected_home(root, 3))
        root[0].set("text", "Все серверы · 3")
        self.assertTrue(expected_home(root, 3))
        root[0].set("text", "Все серверы · 2")
        self.assertIsNone(expected_home(root, 2))
        root[1].set("text", "TT Demo · Нидерланды")
        self.assertTrue(expected_home(root, 2))
        root[2].set("text", "VPN подключён")
        self.assertIsNone(expected_home(root, 2))

    def test_only_exact_button_and_matching_title_and_profile(self):
        root = ET.fromstring(f"""<hierarchy>
            <node package="{APP}" text="Удалить сервер?"/>
            <node package="{APP}" text="TTDemo"/>
            <node package="{APP}" text="Удалить выбранный профиль" clickable="true" enabled="true"/>
            <node package="other" text="Удалить" clickable="true" enabled="true"/>
            <node package="{APP}" content-desc="Удалить" clickable="true" enabled="true"/>
        </hierarchy>""")
        self.assertIs(confirmation(root, False, "Удалить"), root[4])
        self.assertIsNone(confirmation(root, True, "Удалить"))
        root[1].set("text", "Other")
        self.assertIsNone(confirmation(root, False, "Удалить"))
        root[0].set("text", "Сбросить профили?")
        self.assertIs(confirmation(root, True, "Удалить"), root[4])
        root[4].set("enabled", "false")
        self.assertIsNone(confirmation(root, True, "Удалить"))
