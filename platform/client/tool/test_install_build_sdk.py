"""Install only in disposable fixtures. Never contact an SDK repository."""
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from install_build_sdk import install


ZIP_ERROR = ("Warning: An error occurred while preparing SDK package NDK "
             "(Side by side) 28.2.13676358: Error reading Zip content from a SeekableByteChannel.")


class AndroidBuildTools(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="fake SDK ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        platform = self.root / "platforms/android-36"
        platform.mkdir(parents=True)
        (platform / "android.jar").write_bytes(b"fixture")
        for version in ("28.0.13004108", "28.2.13676358"):
            home = self.root / "ndk" / version
            home.mkdir(parents=True)
            (home / "source.properties").write_text(f"Pkg.Revision = {version}\n")
            (home / "ndk-build").write_text("fixture")

    def simulate(self, answers, waits, status):
        manager = self.root / "cmdline-tools/latest/bin/sdkmanager"
        log = io.StringIO()
        with patch("install_build_sdk.subprocess.run") as run, patch("install_build_sdk.time.sleep") as sleep, \
                redirect_stdout(log), redirect_stderr(log):
            run.side_effect = [subprocess.CompletedProcess([], rc, out + "\nprivate-output")
                               for rc, out in answers]
            self.assertEqual(install(manager, self.root), status)
        self.assertNotIn("private-output", log.getvalue())
        self.assertEqual(run.call_count, len(answers))
        expected = (str(manager), f"--sdk_root={self.root}", "platforms;android-36",
                    "ndk;28.0.13004108", "ndk;28.2.13676358")
        for call in run.call_args_list:
            self.assertEqual(call.args[0], expected)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], waits)

    def test_interrupted_download_including_runner_ndk_zip(self):
        self.simulate([(0, "OK")], [], 0)
        self.simulate([(1, ZIP_ERROR), (0, "OK")], [5], 0)
        self.simulate([(1, "Read timed out"), (1, "Premature EOF"), (0, "OK")], [5, 15], 0)

    def test_three_attempts_at_most(self):
        self.simulate([(1, ZIP_ERROR), (1, ZIP_ERROR), (7, ZIP_ERROR)], [5, 15], 7)
        self.simulate([(1, "Connection reset"), (8, "Unexpected failure")], [5], 8)

    def test_integrity_license_and_disk_errors_stop_immediately(self):
        for reason in ("Checksum failed", "SHA-256 mismatch", "certificate invalid",
                       "License not accepted", "Permission denied", "No space left on device"):
            with self.subTest(reason=reason):
                self.simulate([(3, ZIP_ERROR + "\n" + reason)], [], 3)
        self.simulate([(2, "Unrecognized failure")], [], 2)

    def test_success_cannot_hide_a_partial_install(self):
        new = self.root / "ndk/28.2.13676358"
        (new / "ndk-build").unlink()
        self.simulate([(0, "OK")], [], 1)
        (new / "ndk-build").write_text("fixture")
        (new / "source.properties").write_text("Pkg.Revision = 28.2.136763580\n")
        self.simulate([(0, "OK")], [], 1)

    def test_missing_platform_or_secondary_ndk_is_not_success(self):
        jar = self.root / "platforms/android-36/android.jar"
        jar.write_bytes(b"")
        self.simulate([(0, "OK")], [], 1)
        jar.write_bytes(b"fixture")
        (self.root / "ndk/28.0.13004108/source.properties").unlink()
        self.simulate([(0, "OK")], [], 1)


if __name__ == "__main__":
    unittest.main()
