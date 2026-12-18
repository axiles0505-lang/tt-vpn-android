import concurrent.futures
import hashlib
import hmac
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode

from private_pilot import COOKIE, Pilot, make_pilot

SECRET=b"fixture credential used only in automated tests"
O="https://pilot.example.invalid"

def launch(uid, ts, q="test-launch"):
    data={"user":json.dumps({"id":uid},separators=(",",":")),"auth_date":str(ts),"query_id":q}
    key=hmac.digest(b"WebAppData",SECRET,"sha256")
    data["hash"]=hmac.digest(key,"\n".join(f"{k}={data[k]}" for k in sorted(data)).encode(),"sha256").hex()
    return urlencode(data)


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.now=1893456000
        self.p=Pilot(Path(self.tmp.name)/"pilot.db",lambda:self.now)
        self.app=make_pilot(self.p,O,SECRET)

    def call(self,path,method="GET",body=None,**extra):
        data=json.dumps(body).encode() if body is not None else b""
        env={"wsgi.url_scheme":"https","HTTP_HOST":"pilot.example.invalid","HTTP_ORIGIN":O,
             "REQUEST_METHOD":method,"PATH_INFO":path,"wsgi.input":BytesIO(data),"CONTENT_LENGTH":str(len(data)),
             "CONTENT_TYPE":"application/json",**extra}
        headers=[]
        out=b"".join(self.app(env,lambda status,h:headers.extend((status,dict(h)))))
        return int(headers[0].split()[0]),headers[1],out

    def test_isolated_channels_and_shared_member_request(self):
        mid, code=self.p.invite(2,123)
        other, code2=self.p.invite()
        self.assertNotEqual(mid,other)
        token=self.p.enter("web",code)
        mini=self.p.enter("mini",launch(123,self.now),SECRET)
        alternate=self.p.enter("web",code2)
        for channel,key in [("web",mini),("mini",token)]:
            with self.assertRaises(PermissionError): self.p.action(channel,key,"status")
        self.assertTrue(self.p.action("web",token,"request")["requested"])
        self.assertTrue(self.p.action("mini",mini,"request")["requested"])
        self.assertEqual(self.p.pending(),[(mid,self.now)])
        self.assertFalse(self.p.action("web",alternate,"status")["requested"])
        self.assertFalse(self.p.action("mini",mini,"cancel")["requested"])
        self.assertEqual(self.p.pending(),[])
        self.p.revoke(mid)
        for channel,key in [("web",token),("mini",mini)]:
            with self.assertRaises(PermissionError): self.p.action(channel,key,"status")
        self.assertFalse(self.p.action("web",alternate,"status")["requested"])

    def test_invite_once_under_concurrency_and_reissue(self):
        mid,code=self.p.invite()
        def consume():
            try: return self.p.enter("web",code)
            except PermissionError: return None
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            tokens=list(pool.map(lambda _:consume(),range(4)))
        self.assertEqual(sum(bool(t) for t in tokens),1)
        old=self.p.reissue(mid)
        new=self.p.reissue(mid)
        with self.assertRaises(PermissionError): self.p.enter("web",old)
        self.now+=900
        with self.assertRaises(PermissionError): self.p.enter("web",new)
        self.assertNotIn(code.encode(), (Path(self.tmp.name)/"pilot.db").read_bytes())

    def test_session_expiry_and_inactive_member(self):
        mid,code=self.p.invite(1,111)
        t=self.p.enter("web",code)
        self.p.action("web",t,"request")
        self.now+=1800
        with self.assertRaises(PermissionError): self.p.action("web",t,"status")
        self.now+=86400
        with self.assertRaises(PermissionError): self.p.enter("mini",launch(111,self.now),SECRET)
        with self.assertRaises(ValueError): self.p.reissue(mid)
        self.assertEqual(self.p.pending(),[])

    def test_mini_only_trusted_fresh_launches(self):
        mid,_=self.p.invite(1,123)
        for data in [launch(124,self.now),launch(123,self.now-300),launch(123,self.now+1),"not-signed"]:
            with self.assertRaises(PermissionError): self.p.enter("mini",data,SECRET)
        data=launch(123,self.now)
        with self.assertRaises(PermissionError): self.p.enter("mini",data,b"wrong testing credential")
        self.p.enter("mini",data,SECRET)
        with self.assertRaises(PermissionError): self.p.enter("mini",data,SECRET)
        with self.assertRaises(RuntimeError): self.p.enter("mini",data,None)
        self.p.revoke(mid)
        with self.assertRaises(PermissionError): self.p.enter("mini",launch(123,self.now,"other"),SECRET)

    def test_operator_decides_only_current_request(self):
        member,code=self.p.invite(2,123)
        web=self.p.enter("web",code)
        mini=self.p.enter("mini",launch(123,self.now,"a"),SECRET)
        self.p.action("web",web,"request")
        ticket,owner,_=self.p.pending_requests()[0]
        self.assertEqual(owner,member)
        self.p.action("mini",mini,"cancel")
        self.p.action("mini",mini,"request")
        new=self.p.pending_requests()[0][0]
        self.assertNotEqual(ticket,new)
        with self.assertRaises(ValueError): self.p.decide(ticket,"approved")
        self.p.decide(new,"retry")
        self.p.decide(new,"retry")
        with self.assertRaises(ValueError): self.p.decide(new,"approved")
        self.assertEqual(self.p.action("web",web,"status")["review"],"retry")
        self.assertEqual(self.p.pending_requests(),[])
        self.p.action("web",web,"request")
        active=self.p.pending_requests()[0][0]
        self.assertNotIn(active,(ticket,new))
        with self.assertRaises(ValueError): self.p.decide(new,"retry")
        self.p.decide(active,"approved")
        self.assertEqual(self.p.action("mini",mini,"status")["review"],"approved")
        self.assertEqual(self.p.pending_requests(),[])
        self.p.revoke(member)
        with self.assertRaises(ValueError): self.p.decide(active,"approved")

    def test_competing_decisions_and_expired_ticket(self):
        _,code=self.p.invite()
        token=self.p.enter("web",code)
        self.p.action("web",token,"request")
        ticket=self.p.pending_requests()[0][0]
        def decide(which):
            try: self.p.decide(ticket,which); return which
            except ValueError: return None
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            result=list(pool.map(decide,("approved","retry")))
        self.assertEqual(sum(bool(x) for x in result),1)
        self.assertIn(self.p.action("web",token,"status")["review"],result)
        self.now+=8*86400
        with self.assertRaises(ValueError): self.p.decide(ticket,"approved")

    def test_https_origin_cookie_and_closed_routes(self):
        _,code=self.p.invite()
        route="/pilot/api/web/enter"
        self.assertEqual(self.call(route,"POST",{"invite":code},HTTP_ORIGIN="https://other.invalid")[0],403)
        self.assertEqual(self.call(route,"POST",{"invite":code},**{"wsgi.url_scheme":"http","HTTP_X_FORWARDED_PROTO":"https"})[0],403)
        self.assertEqual(self.call(route,"POST",{"invite":code},HTTP_HOST="other.invalid")[0],403)
        self.assertEqual(self.call(route,"POST",{"invite":code},QUERY_STRING="x=y")[0],404)
        for path in ["/sample/session","/v1/me/checkout","/v1/me/feed","/pilot/api/web/admin","/pilot/api/web/review","/"]:
            self.assertEqual(self.call(path)[0],404)
        self.assertEqual(self.call(route,"GET")[0],405)
        self.assertEqual(self.call(route,"POST",{"invite":code,"account":"other"})[0],400)
        status,h,body=self.call(route,"POST",{"invite":code})
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body),{})
        c=h["Set-Cookie"]; self.assertTrue(c.startswith(COOKIE+"="))
        for flag in ["HttpOnly","Secure","SameSite=Strict","Path=/"]: self.assertIn(flag,c)
        self.assertNotIn("Domain=",c)
        cookie=c.split(";")[0]
        self.assertEqual(self.call("/pilot/api/web/status",HTTP_COOKIE=cookie)[0],200)
        self.assertEqual(self.call("/pilot/api/mini/status",HTTP_COOKIE=cookie)[0],403)
        self.assertEqual(self.call("/pilot/api/web/logout","POST",{},HTTP_COOKIE=cookie)[0],200)
        self.assertEqual(self.call("/pilot/api/web/status",HTTP_COOKIE=cookie)[0],403)


if __name__=="__main__": unittest.main()
