"""Build the site-only pilot runtime from a reviewed Git commit, not the working tree."""
import argparse
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile

FILES = (
    "pilot_identity.py", "private_pilot.py", "pilot_wsgi.py",
    "requirements-pilot-wsgi.txt", "tt-vpn-private-pilot.service", "pilot_nginx.conf",
    "web/pilot.html", "web/pilot.css", "web/pilot.js",
)
PREFIX = "platform/billing/"


def build(repo, ref, output):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args])
    rev = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    buffer = io.BytesIO()
    hashes = []
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        def add(path, data):
            entry = tarfile.TarInfo(path)
            entry.mode = 0o644
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
        for filename in FILES:
            path = PREFIX + filename
            mode, kind, oid = git("ls-tree", "--full-tree", rev, "--", path).split(b"\t")[0].split()
            if mode != b"100644" or kind != b"blob":
                raise ValueError(f"Expected regular file: {path}")
            data = git("cat-file", "blob", oid.decode())
            add(path, data)
            hashes.append(f"{hashlib.sha256(data).hexdigest()}  {path}\n")
        add("SOURCE_COMMIT", (rev + "\n").encode())
        add("SHA256SUMS", "".join(hashes).encode())
    with Path(output).open("xb") as target:
        target.write(buffer.getvalue())
    return rev


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("commit", help="Reviewed Git commit SHA")
    cli.add_argument("output", type=Path, help="New .tar file; never overwritten")
    args = cli.parse_args()
    print(build(Path(__file__).resolve().parent, args.commit, args.output))
