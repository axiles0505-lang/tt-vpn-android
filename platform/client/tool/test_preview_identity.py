"""Keep the disposable Android slot consistent across build and smoke checks."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
APP = "com.ttvpn.platform.preview54"
LABEL = "TT VPN Test 54"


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
        main = (ROOT / "lib/main.dart").read_text()
        self.assertEqual(main.count("_appId == '" + APP + "'"), 1)
        self.assertIn("bool get _canPair => _trialBuild &&", main)
        self.assertIn("if (!_canPair) return;", main)
        self.assertIn("platform/qa/pairing_smoke.py", smoke)
        checks = (REPO / ".github/workflows/client-source-checks.yml").read_text()
        self.assertIn("--dart-define=TT_APP_ID=" + APP + " ../compatibility/pairing_flow_test.dart", checks)

    def test_version_and_visible_label_identify_slot_54(self):
        self.assertIn("version: 0.15.18+54", (ROOT / "pubspec.yaml").read_text())
        self.assertIn("0.15.18 · TEST 54", (ROOT / "lib/main.dart").read_text())


if __name__ == "__main__":
    unittest.main()
