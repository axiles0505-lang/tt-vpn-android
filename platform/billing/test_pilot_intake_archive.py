from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys
import unittest

from private_pilot import Pilot
from test_private_pilot import launch, SECRET


class ArchiveTests(unittest.TestCase):
    def test_old_snapshot_can_recover_history_but_no_authority(self):
        with TemporaryDirectory() as work:
            root=Path(work)
            state=root/"original"; state.mkdir(mode=0o700)
            db=state/"private-pilot.sqlite"; db.touch(mode=0o600)
            now=1893456000
            p=Pilot(db,lambda:now)
            uid=482937614
            member,invite=p.invite(2,uid)
            web=p.enter("web",invite)
            proof=launch(uid,now); mini=p.enter("mini",proof,SECRET)
            p.action("web",web,"request")
            ticket,_,_=p.pending_requests()[0]
            p.decide(ticket,"approved")
            _,unspent=p.invite()
            snapshot=root/"archive.json"
            cli=[sys.executable,"-B",str(Path(__file__).with_name("pilot_intake_archive.py"))]
            def run(*args,ok=True):
                result=subprocess.run([*cli,*args],capture_output=True,text=True,timeout=10)
                self.assertEqual(result.returncode==0,ok,result.stderr)
                return result.stdout.strip()
            sha=run("save",state,snapshot)
            run("save",state,snapshot,ok=False)
            self.assertEqual(snapshot.stat().st_mode & 0o777,0o600)
            raw=snapshot.read_text()
            self.assertEqual(json.loads(raw)["historical_requests"],[[ticket,now,"approved"]])
            for private in [web,mini,member,str(uid),invite,proof,unspent]:
                self.assertNotIn(private,raw)
            p.revoke(member); p.enter("web",unspent)  # changes AFTER snapshot
            fresh=root/"new"
            run("restore-quarantined",snapshot,"0"*64,fresh,ok=False)
            self.assertFalse(fresh.exists())
            run("restore-quarantined",snapshot,sha,state,ok=False)
            run("restore-quarantined",snapshot,sha,fresh)
            q=Pilot(fresh/"private-pilot.sqlite",lambda:now)
            self.assertEqual(q.pending(),[])
            with self.assertRaises(ValueError): q.decide(ticket,"approved")
            for channel,value in [("web",invite),("web",unspent),("mini",proof)]:
                with self.assertRaises(PermissionError): q.enter(channel,value,SECRET)
            for channel,key in [("web",web),("mini",mini)]:
                with self.assertRaises(PermissionError): q.action(channel,key,"status")
            self.assertEqual((fresh/"history-only.json").read_text(),raw)
