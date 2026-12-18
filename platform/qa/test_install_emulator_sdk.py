"""Simulate sdkmanager failures without an SDK, network or real delays."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class ImageInstallation(unittest.TestCase):
    def simulate(self, kind, expected, waits, status):
        with tempfile.TemporaryDirectory(prefix="fake sdk ") as folder:
            root = Path(folder)
            manager = root / "sdkmanager"
            manager.write_text("""#!/bin/bash
set -eu
[[ $# == 4 && $1 == --install && $2 == emulator && $3 == platform-tools ]]
[[ $4 == 'system-images;android-35;google_apis;x86_64' ]]
echo call >> calls
n=$(wc -l < calls)
case "$KIND-$n" in
  ok-*|eof-2|slow-3) exit 0 ;;
  eof-1) echo 'Warning: error preparing system image: Premature EOF.' >&2 ;;
  slow-1) echo 'Connection reset' ;;
  slow-2|down-*) echo 'Read timed out' >&2 ;;
  mixed-1) echo 'Premature EOF' ;;
  *) echo 'License not accepted' >&2 ;;
esac
exit 9
""")
            sleep = root / "sleep"
            sleep.write_text('#!/bin/bash\necho "$1" >> pauses\n')
            for path in (manager, sleep):
                path.chmod(0o700)
            result = subprocess.run(
                ["bash", Path(__file__).resolve().with_name("install_emulator_sdk.sh")],
                cwd=root, env=dict(PATH=folder + os.pathsep + os.defpath,
                                   RUNNER_TEMP=folder, KIND=kind),
                capture_output=True, timeout=5, text=True)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertEqual((root / "calls").read_text().split(), ["call"] * expected)
            pauses = root / "pauses"
            self.assertEqual(pauses.read_text().split() if pauses.exists() else [], waits)

    def test_retry_just_the_interrupted_image(self):
        self.simulate("ok", 1, [], 0)
        self.simulate("eof", 2, ["5"], 0)
        self.simulate("slow", 3, ["5", "10"], 0)

    def test_stop_after_three_or_on_a_different_error(self):
        self.simulate("down", 3, ["5", "10"], 9)
        self.simulate("license", 1, [], 9)
        self.simulate("mixed", 2, ["5"], 9)
