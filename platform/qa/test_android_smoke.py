import unittest
from unittest.mock import call, patch
from xml.etree import ElementTree as ET

from android_smoke import (APP, check_launch_status, close_pixel_launcher_anr, filtered_errors,
                           import_field, install_preview, matching_node, tap_node, wait_for)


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
        self.assertIsNone(import_field(tree, "Ссылка или JSON"))
        tree[2].set("content-desc", "Ссылка или JSON")
        self.assertIs(import_field(tree, "Ссылка или JSON"), tree[1])
        self.assertIsNone(import_field(tree))
        tree[2].set("content-desc", "Добавить сервер")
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


class StartupRecoveryTests(unittest.TestCase):
    focus = ("  mCurrentFocus=Window{f6aa05 u0 Application Not Responding: "
             "com.google.android.apps.nexuslauncher}")
    xml = b'''<hierarchy><node package="android" resource-id="android:id/aerr_close"
             class="android.widget.Button" clickable="true" enabled="true"
             bounds="[20,30][60,50]"/></hierarchy>'''

    @patch.dict("android_smoke.os.environ", {"GITHUB_ACTIONS": "true"})
    @patch("android_smoke.adb")
    def test_only_exact_focused_system_button_on_ci_emulator_is_clicked(self, adb):
        root = ET.fromstring(self.xml)
        adb.side_effect = ["1", self.focus, ""]
        self.assertTrue(close_pixel_launcher_anr(root))
        adb.assert_has_calls([
            call("shell", "getprop", "ro.kernel.qemu"),
            call("shell", "dumpsys", "window"),
            call("shell", "input", "tap", "40", "40"),
        ])

        for focus in (
            self.focus.replace("com.google.android.apps.nexuslauncher", APP),
            self.focus.replace("mCurrentFocus", "otherWindow"),
            self.focus.replace("nexuslauncher", "nexuslauncher.other"),
            "mCurrentFocus=Window{f6aa05 u0 Error Dialog}",
        ):
            adb.reset_mock()
            adb.side_effect = ["1", focus]
            self.assertFalse(close_pixel_launcher_anr(root))
            self.assertEqual(adb.call_count, 2)

        for attr, value in (("resource-id", "android:id/aerr_wait"), ("package", APP),
                            ("clickable", "false"), ("enabled", "false")):
            adb.reset_mock()
            invalid = ET.fromstring(self.xml)
            invalid[0].set(attr, value)
            self.assertFalse(close_pixel_launcher_anr(invalid))
            adb.assert_not_called()

    @patch.dict("android_smoke.os.environ", {"GITHUB_ACTIONS": "true"})
    @patch("android_smoke.adb")
    def test_android15_system_text_action_and_focus_outside_windows_section(self, adb):
        root = ET.fromstring(self.xml)
        root[0].set("class", "android.widget.TextView")
        root[0].set("text", "Close app")

        def command(*args):
            if args[:2] == ("shell", "getprop"):
                return "1"
            if args == ("shell", "dumpsys", "window"):
                return "WINDOW MANAGER DISPLAY CONTENTS\n" + self.focus + "\nWINDOW MANAGER WINDOWS"
            return ""

        adb.side_effect = command
        self.assertTrue(close_pixel_launcher_anr(root))
        adb.assert_called_with("shell", "input", "tap", "40", "40")
        for label in ("Wait", "Close app later", ""):
            adb.reset_mock()
            root[0].set("text", label)
            self.assertFalse(close_pixel_launcher_anr(root))
            adb.assert_not_called()

    @patch.dict("android_smoke.os.environ", {"GITHUB_ACTIONS": "true"})
    @patch("android_smoke.adb")
    def test_multiple_focus_records_or_actions_never_authorize_dismissal(self, adb):
        root = ET.fromstring(self.xml)
        adb.side_effect = ["1", self.focus + "\n  mCurrentFocus=Window{f6a155 u0 " + APP + "}"]
        self.assertFalse(close_pixel_launcher_anr(root))
        self.assertEqual(adb.call_count, 2)
        adb.reset_mock()
        root.append(ET.fromstring(self.xml)[0])
        self.assertFalse(close_pixel_launcher_anr(root))
        adb.assert_not_called()

    @patch.dict("android_smoke.os.environ", {"GITHUB_ACTIONS": "false"})
    @patch("android_smoke.adb")
    def test_no_dialog_action_outside_ci(self, adb):
        self.assertFalse(close_pixel_launcher_anr(ET.fromstring(self.xml)))
        adb.assert_not_called()

    @patch.dict("android_smoke.os.environ", {"GITHUB_ACTIONS": "true"})
    @patch("android_smoke.adb", return_value="0")
    def test_no_dialog_action_on_physical_phone(self, adb):
        self.assertFalse(close_pixel_launcher_anr(ET.fromstring(self.xml)))
        adb.assert_called_once_with("shell", "getprop", "ro.kernel.qemu")

    @patch("android_smoke.close_pixel_launcher_anr", return_value=True)
    @patch("android_smoke.sleep")
    @patch("android_smoke.adb")
    def test_recovery_requires_fresh_expected_ui_and_is_not_repeated(self, adb, sleep, close):
        initial = self.xml.replace(b"</hierarchy>",
            f'<node package="{APP}" text="expected" /></hierarchy>'.encode())
        valid = f'<hierarchy><node package="{APP}" text="expected" /></hierarchy>'.encode()
        # Even if the first dump exposes a match behind a modal, discard it.
        dumps = iter((initial, self.xml, valid))
        adb.side_effect = lambda *args, **kw: (
            next(dumps) if args[:2] == ("exec-out", "cat") else "ok")
        selector = lambda root: matching_node(root, "expected")
        self.assertEqual(wait_for(selector, "expected UI", recover_launcher_anr=True)
                         .get("text"), "expected")
        self.assertEqual(sum(call.args[:2] == ("exec-out", "cat")
                             for call in adb.call_args_list), 3)
        close.assert_called_once()
