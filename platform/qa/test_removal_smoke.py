import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from removal_smoke import (APP, built_in_preview, confirmation, exercise, exercise_routing, expected_home,
                           export_approval, export_demo, import_demo, routing_save)
from backup_smoke import picker_target


class RemovalGuards(unittest.TestCase):
    def test_requires_the_disposable_preview_before_any_action(self):
        with patch("removal_smoke.check_device", side_effect=RuntimeError), \
                patch("removal_smoke.wait_for") as wait:
            with self.assertRaises(RuntimeError):
                exercise()
            with self.assertRaises(RuntimeError):
                import_demo()
            with self.assertRaises(RuntimeError):
                export_demo()
            with self.assertRaises(RuntimeError):
                built_in_preview()
            with self.assertRaises(RuntimeError):
                exercise_routing()
            wait.assert_not_called()

    def test_export_requires_warning_and_one_explicit_action_in_the_preview(self):
        tree = ET.fromstring(f"""<hierarchy>
            <node package="{APP}" text="Экспорт данных доступа"/>
            <node package="other" text="Экспорт не шифруется."/>
            <node package="{APP}" content-desc="Продолжить" enabled="true" clickable="true"/>
            <node package="other" text="Продолжить" enabled="true" clickable="true"/>
        </hierarchy>""")
        self.assertIsNone(export_approval(tree))
        tree[1].set("package", APP)
        self.assertIs(export_approval(tree), tree[2])
        tree[3].set("package", APP)
        self.assertIsNone(export_approval(tree))
        tree[3].set("enabled", "false")
        tree[2].set("content-desc", "Продолжить сейчас")
        self.assertIsNone(export_approval(tree))

    def test_routing_needs_correct_mode_and_unique_enabled_save(self):
        root = ET.fromstring(f"""<hierarchy>
            <node package="{APP}" text="Режим VPN"/>
            <node package="other" text="Сохранить" clickable="true" enabled="true"/>
            <node package="{APP}" text="Сохранить (1)" clickable="true" enabled="true"/>
            <node package="{APP}" content-desc="Сохранить" clickable="true" enabled="true"/>
        </hierarchy>""")
        self.assertIsNone(routing_save(root))
        root[0].set("text", "Ограничения по приложениям отключены")
        self.assertIs(routing_save(root), root[3])
        root[3].set("enabled", "false")
        self.assertIsNone(routing_save(root))
        root[3].set("enabled", "true")
        root[2].set("text", "Сохранить")
        self.assertIsNone(routing_save(root))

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
