"""Test CI wiring using a disposable Gradle home, without a network or SDK."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT.parents[1] / ".github/workflows/android-smart-routing.yml"


class GradleBootstrapTests(unittest.TestCase):
    def run_bootstrap(self, status, marker):
        text = WORKFLOW.read_text()
        start = text.index("      - name: Verify the Flutter Gradle plugin classpath")
        end = text.index("      - name: Android native core", start)
        script = text[start:end].split("run: |\n", 1)[1]
        with tempfile.TemporaryDirectory(prefix="tt gradle ") as folder:
            runner = Path(folder)
            sdk = runner / "flutter sdk"
            (sdk / "packages/flutter_tools/gradle").mkdir(parents=True)
            (runner / "android").mkdir()
            (runner / "tool").symlink_to(ROOT / "tool", target_is_directory=True)
            (runner / "android/gradlew").write_text("""
                set -eu
                test "$GRADLE_USER_HOME" = "$RUNNER_TEMP/tt-gradle"
                test "$3" = -p
                test "$4" = "$FLUTTER_ROOT/packages/flutter_tools/gradle"
                test "$5" = help
                cmp tool/flutter-plugin-repositories.gradle "$GRADLE_USER_HOME/init.d/tt-flutter.gradle"
                echo "$MARKER"
                exit "$STATUS"
            """)
            env = dict(PATH=os.defpath, RUNNER_TEMP=folder, FLUTTER_ROOT=str(sdk),
                       GITHUB_ENV=str(runner / "env"), STATUS=str(status), MARKER=marker)
            result = subprocess.run(["bash", "-c", script], cwd=runner, env=env,
                                    timeout=5, capture_output=True, text=True)
            self.assertEqual((runner / "env").read_text(),
                             f"GRADLE_USER_HOME={runner}/tt-gradle\n")
            return result.returncode

    def test_isolated_classpath_and_failure_propagation(self):
        message = "TT: configured Flutter plugin repositories"
        self.assertEqual(self.run_bootstrap(0, message), 0)
        self.assertNotEqual(self.run_bootstrap(1, message), 0)
        self.assertNotEqual(self.run_bootstrap(0, "init script not loaded"), 0)


if __name__ == "__main__":
    unittest.main()
