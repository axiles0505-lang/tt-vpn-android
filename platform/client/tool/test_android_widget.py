import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from android_widget import install_widget


class WidgetGeneratorTests(unittest.TestCase):
    def test_widget_resources_and_private_action(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            main = target / "app/src/main"
            activity = main / "kotlin/com/ttvpn/tt_vpn/MainActivity.kt"
            activity.parent.mkdir(parents=True)
            activity.write_text(
                "package com.ttvpn.tt_vpn\nimport io.flutter.embedding.android.FlutterActivity\n"
                "class MainActivity: FlutterActivity()\n", encoding="utf-8")
            manifest = main / "AndroidManifest.xml"
            manifest.write_text(
                '<manifest xmlns:android="http://schemas.android.com/apk/res/android">'
                '<application><activity android:name=".MainActivity" android:exported="true"/>'
                '</application></manifest>', encoding="utf-8")
            install_widget(target)
            ns = "{http://schemas.android.com/apk/res/android}"
            application = ET.parse(manifest).getroot().find("application")
            receiver = application.find("receiver")
            self.assertEqual(receiver.get(ns + "exported"), "false")
            private = application.findall("activity")[1]
            self.assertEqual(private.get(ns + "exported"), "false")
            self.assertEqual(private.get(ns + "name"), "com.ttvpn.tt_vpn.WidgetToggleActivity")
            info = ET.parse(main / "res/xml/tt_widget_info.xml").getroot()
            self.assertEqual(info.get(ns + "targetCellWidth"), "2")
            self.assertEqual(info.get(ns + "targetCellHeight"), "1")
            self.assertEqual(info.get(ns + "updatePeriodMillis"), "0")
            layout = ET.parse(main / "res/layout/tt_widget.xml").getroot()
            self.assertEqual(layout[0].get(ns + "src"), "@drawable/tt_launcher_art")
            kotlin = (activity.parent / "TTWidget.kt").read_text(encoding="utf-8")
            self.assertIn("FLAG_IMMUTABLE", kotlin)
            self.assertIn("WidgetAction.mark()", kotlin)
            self.assertIn("WidgetAction.take()", activity.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
