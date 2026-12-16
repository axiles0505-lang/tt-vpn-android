import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from android_smoke import (APP, check_launch_status, filtered_errors, import_field,
                           install_preview, matching_node, tap_node)


class PreviewTests(unittest.TestCase):
    def test_require_successful_activity_start(self):
        check_launch_status("Starting: Intent {}\nStatus: ok\nWaitTime: 17")
        for value in ("Status: timeout", "Status: okay", "", "Warning: Status: ok"):
            with self.assertRaises(RuntimeError):
                check_launch_status(value)

    def test_taps_require_an_enabled_preview_button(self):
        root = ET.fromstring(f"""
            <hierarchy>
                <node package="other" text="Подписки" clickable="true" enabled="true"/>
                <node package="{APP}" text="Подписки" clickable="false" enabled="true"/>
                <node package="{APP}" text="Подписки" clickable="true" enabled="false"/>
            </hierarchy>""")
        self.assertIsNone(matching_node(root, "подписки", clickable=True))
        self.assertIs(matching_node(root, "подписки"), root[1])
        button = ET.SubElement(root, "node", {"package": APP, "clickable": "true",
                                              "enabled": "true", "content-desc": "ПОДПИСКИ"})
        self.assertIs(matching_node(root, "Подписки", clickable=True), button)

    def test_limit_startup_diagnostics(self):
        fatal = "F/DEBUG   ( 123): signal 4 (SIGILL)"
        raw = "\n".join([fatal, "E/Other: error: device",
                         "E/flutter: https://unit.invalid/sub",
                         "E/flutter: password is invalid", "E/Go: x@y.invalid"])
        self.assertEqual(filtered_errors(raw), [fatal])
        self.assertEqual(len(filtered_errors((fatal + "\n") * 60)), 28)

    @patch("android_smoke.adb")
    def test_preview_install_and_native_companion_are_distinct(self, adb):
        def details(abi):
            return "TTCompactWidget TTWidget versionName=0.15.1 primaryCpuAbi=" + abi
        adb.side_effect = ["Success", details("arm64-v8a"), "Success", details("x86_64")]
        install_preview("package", "arm64-v8a")
        install_preview("companion", "x86_64", replace=True)
        self.assertEqual(adb.call_args_list[0].args, ("install", "--abi", "arm64-v8a",
            "package/build/app/outputs/flutter-apk/app-release.apk"))
        self.assertEqual(adb.call_args_list[2].args, ("install", "-r", "--abi", "x86_64",
            "companion/build/app/outputs/flutter-apk/app-release.apk"))
        adb.side_effect = ["Success", details("arm64-v8a")]
        with self.assertRaises(RuntimeError):
            install_preview("companion", "x86_64", replace=True)

    def test_require_the_import_dialog_and_a_unique_private_field_without_hint(self):
        tree = ET.fromstring(f'''
            <hierarchy>
                <node package="other" class="android.widget.EditText" enabled="true"/>
                <node package="{APP}" class="android.widget.EditText" enabled="true"
                      password="true" text="" content-desc=""/>
            </hierarchy>''')
        self.assertIsNone(import_field(tree))
        ET.SubElement(tree, "node", {"package": APP, "content-desc": "Добавить сервер"})
        self.assertIs(import_field(tree), tree[1])
        tree[1].set("password", "false")
        self.assertIsNone(import_field(tree))
        tree[1].set("password", "true")
        tree[0].set("package", APP)
        self.assertIsNone(import_field(tree))

    @patch("android_smoke.adb")
    def test_invalid_or_hidden_targets_never_receive_an_input(self, adb):
        for bounds in ("", "[-7,1][8,3]", "[0,2][0,4]", "[0,0][8,0]"):
            with self.assertRaises(RuntimeError):
                tap_node(ET.Element("node", package=APP, bounds=bounds))
        with self.assertRaises(RuntimeError):
            tap_node(ET.Element("node", package="other", bounds="[0,0][12,12]"))
        adb.assert_not_called()
