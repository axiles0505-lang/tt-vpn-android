"""Resolve the locked Flutter inputs before analysis or native patching in CI."""
import re
import subprocess
import sys
import time
from pathlib import Path

COMMAND = ("flutter", "pub", "get", "--enforce-lockfile")
NETWORK = re.compile(
    r"failed to connect to .+ port [0-9]+|could not resolve host|"
    r"connection (?:reset by peer|timed out)|temporary failure in name resolution|"
    r"failed host lookup|the requested url returned error: (?:502|503|504)\b",
    re.IGNORECASE,
)
PERMANENT = re.compile(
    r"certificate|authentication failed|permission denied|version solving failed|"
    r"checksum|content.hash|sha256|lockfile|repository not found|not a valid object",
    re.IGNORECASE,
)


def resolve():
    for delay in (5, 15, None):
        result = subprocess.run(COMMAND, cwd=Path(__file__).resolve().parents[1],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace")
        if result.returncode == 0:
            print("Locked Flutter dependencies ready")
            return 0
        output = result.stdout
        permanent = PERMANENT.search(output)
        transient = NETWORK.search(output)
        if permanent or not transient or delay is None:
            reason = permanent.group(0) if permanent else (
                "download unavailable" if transient else "dependency resolution")
            # Avoid sending remote URLs, headers or package-manager command lines to CI logs.
            print(f"Flutter packages failed ({reason}, status {result.returncode})", file=sys.stderr)
            return result.returncode
        print(f"Temporary connection failure fetching packages. Retrying in {delay}s.", flush=True)
        time.sleep(delay)


if __name__ == "__main__":
    sys.exit(resolve())
