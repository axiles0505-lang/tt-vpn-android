"""Keep the disposable Android slot consistent across build and smoke checks."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
APP = "com.ttvpn.platform.preview39"
LABEL = "TT VPN Test 39"


class PreviewIdentityTests(unittest.TestCase):
    def test_build_and_device_guards_use_the_same_isolated_slot(self):
        build = (REPO / ".github/workflows/android-smart-routing.yml").read_text()
        smoke = (REPO / ".github/workflows/android-smoke.yml").read_text()
        host = (ROOT / "tool/prepare_host.py").read_text()
        android = (REPO / "platform/qa/android_smoke.py").read_text()
        backup = (REPO / "platform/qa/backup_smoke.py").read_text()
        for source in (build, smoke, host, android, backup):
            self.assertIn(APP, source)
        for source in (build, smoke, host):
            self.assertIn(LABEL, source)
        self.assertEqual(build.count("--dart-define=TT_APP_ID=" + APP), 2)
        self.assertIn('APP = "' + APP + '"', android)
        self.assertIn('APP != "' + APP + '"', backup)

    def test_version_and_visible_label_identify_slot_39(self):
        self.assertIn("version: 0.15.3+39", (ROOT / "pubspec.yaml").read_text())
        self.assertIn("0.15.3 · TEST 39", (ROOT / "lib/main.dart").read_text())


if __name__ == "__main__":
    unittest.main()
