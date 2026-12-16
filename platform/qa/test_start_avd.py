"""Exercise path resolution without accessing an SDK, a device or a network."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class BootTests(unittest.TestCase):
    def run_script(self, mode):
        with tempfile.TemporaryDirectory(prefix="test avd ") as folder:
            sdk = Path(folder)
            tools = sdk / "platform-tools"
            tools.mkdir()

            def fake(name, body):
                executable = tools / name
                executable.write_text("#!/bin/bash\nset -eu\n" + body)
                executable.chmod(0o700)

            fake("avdmanager", """
                while [[ $1 != --path ]]; do shift; done
                [[ "$2" == "$ANDROID_AVD_HOME/tt_smoke.avd" ]]
                [[ "$MODE" != invalid ]] || exit 0
                mkdir -p "$2"
                echo 'hw.cpu.arch=x86_64' > "$2/config.ini"
                if [[ $MODE == registered ]]; then
                    printf 'path=%s\\nkeep=true\\n' "$2" > "$ANDROID_AVD_HOME/tt_smoke.ini"
                fi
            """)
            fake("emulator", """
                if [[ "$1" == -list-avds ]]; then
                  grep -Fqx "path=$ANDROID_AVD_HOME/tt_smoke.avd" "$ANDROID_AVD_HOME/tt_smoke.ini"
                  if [[ $MODE == registered ]]; then
                    grep -Fxq 'keep=true' "$ANDROID_AVD_HOME/tt_smoke.ini"
                  fi
                  [[ $MODE != missing ]] && echo tt_smoke
                  exit 0
                fi
                [[ "$1" == -avd && "$2" == tt_smoke ]]
                sleep 0.25
            """)
            fake("adb", """
                if [[ $* == *sys.boot_completed* ]]; then echo 1; fi
                if [[ $* == *abilist* ]]; then echo arm64-v8a; fi
            """)
            env = dict(PATH=os.defpath, RUNNER_TEMP=folder, ANDROID_HOME=folder, MODE=mode)
            return subprocess.run(["bash", Path(__file__).with_name("start_avd.sh")],
                                  env=env, timeout=5, capture_output=True, text=True)

    def test_device_with_and_without_generated_pointer(self):
        for mode in ("registered", "other_directory"):
            with self.subTest(mode=mode):
                result = self.run_script(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("arm64-v8a", result.stdout)

    def test_fail_before_boot_if_config_is_not_usable(self):
        for mode in ("invalid", "missing"):
            with self.subTest(mode=mode):
                result = self.run_script(mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("arm64-v8a", result.stdout)
