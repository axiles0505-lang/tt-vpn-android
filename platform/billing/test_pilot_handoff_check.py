"""Run the actual operator command on temporary synthetic pilot records."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from private_pilot import Pilot


class HandoffTest(unittest.TestCase):
    def test_operator_must_match_current_member_and_submission(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            db = state / "private-pilot.sqlite"
            def check(m, t, ok):
                r = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("pilot_handoff_check.py")),
                                    "--state-dir", str(state), m, t], capture_output=True, text=True, timeout=4)
                self.assertEqual(r.returncode, 0 if ok else 1, r.stderr)
                self.assertNotIn(m, r.stdout + r.stderr)
                self.assertNotIn(t, r.stdout + r.stderr)
            check("0"*24, "0"*32, False)
            self.assertFalse(db.exists())
            p = Pilot(db)
            db.chmod(0o600)
            m, inv = p.invite()
            other, _ = p.invite()
            sess = p.enter("web", inv)
            def request():
                p.action("web", sess, "request")
                return p.pending_requests()[0][0]
            t = request()
            check(m, t, False)
            p.decide(t, "retry")
            check(m, t, False)
            t2 = request()
            p.decide(t2, "approved")
            before = db.read_bytes()
            check(m, t, False)
            check(other, t2, False)
            check(m, t2, True)
            self.assertEqual(db.read_bytes(), before)
            p.action("web", sess, "cancel")
            check(m, t2, False)
            t3 = request()
            p.decide(t3, "approved")
            p.revoke(m)
            check(m, t3, False)
            p.clock = lambda: time.time()-90000
            old, inv = p.invite(1)
            p.action("web", p.enter("web", inv), "request")
            expired = p.pending_requests()[0][0]
            p.decide(expired, "approved")
            check(old, expired, False)
