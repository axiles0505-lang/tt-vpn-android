import hashlib
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

from build_site_bundle import FILES, PREFIX, build


class SiteBundle(unittest.TestCase):
    def test_committed_files_only_and_isolated_runtime(self):
        src = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            billing = repo / PREFIX
            billing.mkdir(parents=True)
            for name in FILES:
                dst = billing / name
                dst.parent.mkdir(exist_ok=True)
                dst.write_bytes((src / name).read_bytes())
            (billing / "build_site_bundle.py").write_bytes((src / "build_site_bundle.py").read_bytes())
            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.PIPE)
            git("init")
            (billing / "operator-secret.txt").write_text("deliberately excluded synthetic marker")
            git("add", ".")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "commit", "-m", "Fixture")
            original = (billing / "web/pilot.html").read_bytes()
            (billing / "web/pilot.html").write_text("uncommitted")
            out = root / "release.tar"
            rev = build(repo, "HEAD", out)
            second = root / "second.tar"
            # Invoke the documented CLI with its script nested below the Git root.
            subprocess.run([sys.executable, "-B", str(billing / "build_site_bundle.py"),
                            rev, str(second)], cwd=root, stdout=subprocess.PIPE, check=True)
            self.assertEqual(out.read_bytes(), second.read_bytes())
            with self.assertRaises(FileExistsError):
                build(repo, rev, out)
            deploy = root / "unpacked"
            with tarfile.open(out) as tar:
                self.assertEqual(sorted(tar.getnames()), sorted(
                    [PREFIX + x for x in FILES] + ["SHA256SUMS", "SOURCE_COMMIT"]))
                for member in tar:
                    self.assertTrue(member.isfile())
                    target = deploy / member.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(tar.extractfile(member).read())
            self.assertEqual((deploy / "SOURCE_COMMIT").read_text().strip(), rev)
            for line in (deploy / "SHA256SUMS").read_text().splitlines():
                digest, name = line.split("  ")
                self.assertEqual(hashlib.sha256((deploy / name).read_bytes()).hexdigest(), digest)
            self.assertEqual((deploy / PREFIX / "web/pilot.html").read_bytes(), original)
            subprocess.run([sys.executable, "-E", "-s", "-B", "private_pilot.py",
                            "--state-dir", str(root / "state"), "invite"],
                           cwd=deploy / PREFIX, stdout=subprocess.DEVNULL, check=True)
