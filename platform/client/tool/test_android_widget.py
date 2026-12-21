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
            receivers = application.findall("receiver")
            self.assertEqual(len(receivers), 3)
            for receiver in receivers:
                self.assertEqual(receiver.get(ns + "exported"), "false")
            self.assertTrue(receivers[1].get(ns + "name").endswith(".TTCompactWidget"))
            private = receivers[2]
            self.assertEqual(private.get(ns + "exported"), "false")
            self.assertEqual(private.get(ns + "name"), "com.ttvpn.tt_vpn.WidgetToggleReceiver")
            info = ET.parse(main / "res/xml/tt_widget_info.xml").getroot()
            self.assertEqual(info.get(ns + "targetCellWidth"), "2")
            self.assertEqual(info.get(ns + "targetCellHeight"), "1")
            self.assertEqual(info.get(ns + "updatePeriodMillis"), "0")
            layout = ET.parse(main / "res/layout/tt_widget.xml").getroot()
            self.assertEqual(layout[0].get(ns + "src"), "@drawable/tt_launcher_art")
            self.assertEqual(layout[1].tag, "ImageView")
            self.assertEqual(layout[1].get(ns + "src"), "@drawable/tt_power_unknown")
            self.assertIsNone(layout[1].get(ns + "text"))
            compact = ET.parse(main / "res/xml/tt_widget_compact_info.xml").getroot()
            self.assertEqual(compact.get(ns + "targetCellWidth"), "1")
            self.assertEqual(compact.get(ns + "targetCellHeight"), "1")
            root = ET.parse(main / "res/layout/tt_widget_compact.xml").getroot()
            self.assertEqual(len(root), 2)
            self.assertEqual(root[0].get(ns + "src"), "@drawable/tt_compact_unknown")
            self.assertEqual(root[0].get(ns + "scaleType"), "fitCenter")
            self.assertEqual(root[0].get(ns + "padding"), "2dp")
            self.assertEqual(root[1].get(ns + "src"), "@drawable/tt_launcher_art")
            self.assertEqual(root[1].get(ns + "padding"), "10dp")
            for name in ("connected", "pending", "off", "unknown"):
                frame = ET.parse(main / f"res/drawable/tt_compact_{name}.xml").getroot()
                self.assertEqual(frame.tag, "vector")
                self.assertEqual(frame.get(ns + "viewportWidth"), frame.get(ns + "viewportHeight"))
                self.assertEqual(frame.find("path").get(ns + "strokeWidth"), "1.8")
                vector = ET.parse(main / f"res/drawable/tt_power_{name}.xml").getroot()
                self.assertEqual(vector.tag, "vector")
                self.assertIsNotNone(vector.find("path").get(ns + "strokeColor"))
            kotlin = (activity.parent / "TTWidget.kt").read_text(encoding="utf-8")
            self.assertIn('"connected" -> R.drawable.tt_compact_connected', kotlin)
            self.assertIn('else -> R.drawable.tt_compact_unknown', kotlin)
            self.assertIn("setImageViewResource(R.id.tt_widget_toggle, powerIcon())", kotlin)
            self.assertIn("setImageViewResource(R.id.tt_compact_frame, background())", kotlin)
            self.assertNotIn("setTextColor(R.id.tt_widget_toggle", kotlin)
            self.assertIn("FLAG_IMMUTABLE", kotlin)
            self.assertIn("PendingIntent.getBroadcast", kotlin)
            self.assertIn("TTWidgetRuntime.toggle(app)", kotlin)
            self.assertNotIn("startActivity(", kotlin)
            activity_source = activity.read_text(encoding="utf-8")
            writer = activity.parents[4] / "java/com/ttvpn/backup/TTDocumentWriter.java"
            self.assertEqual(writer.read_bytes(),
                             (Path(__file__).parent / "backup/TTDocumentWriter.java").read_bytes())
            self.assertIn("TTDocumentWriter.save", activity_source)
            self.assertIn('resolver.openOutputStream(uri, "wt")', activity_source)
            self.assertIn('resolver.openInputStream(uri)', activity_source)
            self.assertIn('TTDocumentWriter.Result.VERIFIED -> pending.second.success(true)', activity_source)
            self.assertIn('pendingExport?.first?.fill(0)', activity_source)
            store = (activity.parent / "TTProfileStore.kt").read_text(encoding="utf-8")
            self.assertTrue(store.startswith("package com.ttvpn.tt_vpn\n"))
            self.assertIn("val profiles = TTProfileStore()", activity_source)
            self.assertIn('"resetUnreadableProfiles"', activity_source)
            self.assertNotIn("qaLoad", activity_source)
            self.assertNotIn("qaSave", activity_source)
            self.assertNotIn("qaReset", activity_source)
            self.assertIn('context.noBackupFilesDir, "profiles-v1.enc"', store)
            self.assertIn('"tt-vpn-profiles-v1"', store)
            self.assertRegex(activity_source,
                             r"result\.success\(output\)\s*} finally \{\s*output\.fill\(0\)")
            self.assertIn("TTWidgetRuntime.select", activity_source)
            self.assertIn("TTWidgetRuntime.protectionStatus", activity_source)
            self.assertIn("Settings.ACTION_VPN_SETTINGS", activity_source)
            self.assertNotIn("SUPPORTS_ALWAYS_ON", manifest.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
