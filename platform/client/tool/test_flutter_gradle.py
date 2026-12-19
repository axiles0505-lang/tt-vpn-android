"""Test CI wiring using a disposable Gradle home, without a network or SDK."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT.parents[1] / ".github/workflows/android-smart-routing.yml"


class GradleBootstrapTests(unittest.TestCase):
    def run_bootstrap(self, status, marker, *, retry=None, failure=""):
        """If retry is set, expect exactly one refresh and check its own result."""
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
            sleep = runner / "sleep"
            sleep.write_text('#!/bin/bash\ntest "$1" = 10 && echo waited >> pause\n')
            sleep.chmod(0o700)
            (runner / "android/gradlew").write_text("""
                set -eu
                test "$GRADLE_USER_HOME" = "$RUNNER_TEMP/tt-gradle"
                test "$3" = -p
                test "$4" = "$FLUTTER_ROOT/packages/flutter_tools/gradle"
                test "$5" = help
                cmp tool/flutter-plugin-repositories.gradle "$GRADLE_USER_HOME/init.d/tt-flutter.gradle"
                echo call >> calls
                if [[ $(wc -l < calls) -eq 1 ]]; then
                  test "$#" -eq 5
                  echo "$MARKER"
                  echo "$FAILURE" >&2
                  exit "$STATUS"
                fi
                test "$#" -eq 6 && test "$6" = --refresh-dependencies || exit 99
                echo "$NEXT_MARKER"
                exit "$NEXT_STATUS"
            """)
            next_status, next_marker = retry or (99, "")
            env = dict(PATH=folder + os.pathsep + os.defpath, RUNNER_TEMP=folder,
                       FLUTTER_ROOT=str(sdk), FAILURE=failure,
                       NEXT_STATUS=str(next_status), NEXT_MARKER=next_marker,
                       GITHUB_ENV=str(runner / "env"), STATUS=str(status), MARKER=marker)
            result = subprocess.run(["bash", "-c", script], cwd=runner, env=env,
                                    timeout=5, capture_output=True, text=True)
            self.assertEqual((runner / "env").read_text(),
                             f"GRADLE_USER_HOME={runner}/tt-gradle\n")
            self.assertEqual((runner / "calls").read_text().split(), ["call"] * (2 if retry else 1))
            self.assertEqual((runner / "pause").exists(), retry is not None)
            return result.returncode

    def test_isolated_classpath_and_failure_propagation(self):
        message = "TT: configured Flutter plugin repositories"
        self.assertEqual(self.run_bootstrap(0, message), 0)
        self.assertNotEqual(self.run_bootstrap(1, message), 0)
        self.assertNotEqual(self.run_bootstrap(0, "init script not loaded"), 0)


    def test_pinned_kotlin_plugin_lookup_retried_only_once(self):
        message = "TT: configured Flutter plugin repositories"
        error = ("- Plugin Repositories (could not resolve plugin artifact "
                 "'org.gradle.kotlin.kotlin-dsl:org.gradle.kotlin.kotlin-dsl.gradle.plugin:6.4.2')")
        self.assertEqual(self.run_bootstrap(1, message, retry=(0, message), failure=error), 0)
        self.assertEqual(self.run_bootstrap(1, message, retry=(7, message), failure=error), 7)
        self.assertNotEqual(self.run_bootstrap(1, message, retry=(0, ""), failure=error), 0)
        self.assertNotEqual(self.run_bootstrap(1, "", failure=error), 0)
        self.assertNotEqual(self.run_bootstrap(1, message, failure=error.replace("6.4.2", "6.4.3")), 0)
        for text in ("certificate", "checksum", "verification failed", "PKIX", "permission denied"):
            with self.subTest(reason=text):
                self.assertEqual(self.run_bootstrap(8, message, failure=error + "\n" + text), 8)


if __name__ == "__main__":
    unittest.main()
