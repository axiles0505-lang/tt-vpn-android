"""Install the preview build tools using the existing Android SDK manager."""
from pathlib import Path
import re
import subprocess
import sys
import time


NDKS = ("28.0.13004108", "28.2.13676358")
TRANSIENT = re.compile(
    r"Premature EOF|Connection reset|(?:Read|Connect) timed out|"
    r"Error reading Zip content from a SeekableByteChannel", re.I)
PERMANENT = re.compile(
    r"checksum|sha-?(?:1|256|512)\b|signature|certificate|license.+(?:not accepted|not been accepted)|"
    r"permission denied|access denied|no space left|disk quota|read-only file system", re.I)


def complete(root):
    # A previous attempt may have left metadata without the actual tools.
    try:
        jar = root / "platforms/android-36/android.jar"
        if not jar.is_file() or not jar.stat().st_size:
            return False
        for revision in NDKS:
            home = root / "ndk" / revision
            properties = (home / "source.properties").read_text()
            if not re.search(r"^Pkg\.Revision\s*=\s*" + re.escape(revision) + r"\s*$",
                             properties, re.MULTILINE):
                return False
            launcher = home / "ndk-build"
            if not launcher.is_file() or not launcher.stat().st_size:
                return False
    except (OSError, UnicodeError):
        return False
    return True


def install(manager, root):
    cmd = (str(manager), f"--sdk_root={root}", "platforms;android-36",
           *("ndk;" + revision for revision in NDKS))
    for delay in (5, 15, None):
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace")
        if result.returncode == 0:
            if complete(root):
                print("Android SDK 36 and both pinned NDK revisions ready")
                return 0
            print("Incomplete Android SDK or NDK installation", file=sys.stderr)
            return 1
        # Do not log repository URLs, retry integrity failures, or replace a
        # pinned version. Only sdkmanager may fetch and validate the packages.
        blocked = PERMANENT.search(result.stdout)
        interrupted = TRANSIENT.search(result.stdout)
        if blocked or not interrupted or delay is None:
            reason = "download interrupted" if interrupted and not blocked else "installation failed"
            print(f"Android SDK {reason} (status {result.returncode})", file=sys.stderr)
            return result.returncode
        print(f"Interrupted Android SDK transfer. Retrying in {delay}s.", flush=True)
        time.sleep(delay)


if __name__ == "__main__":
    sys.exit(install(Path(sys.argv[1]), Path(sys.argv[2])))
