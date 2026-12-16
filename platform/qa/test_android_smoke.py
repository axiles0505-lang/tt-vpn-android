import unittest
from xml.etree import ElementTree as ET

from android_smoke import APP, check_launch_status, matching_node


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
