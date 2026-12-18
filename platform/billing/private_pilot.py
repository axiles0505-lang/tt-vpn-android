"""Invitation-only, no-charge intake. Never imports the demo or a payment adapter."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from http.cookies import SimpleCookie, CookieError
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import time
from urllib.parse import urlsplit
from socketserver import ThreadingMixIn
from wsgiref.simple_server import make_server, WSGIRequestHandler, WSGIServer

from pilot_identity import unique_object, verify_init_data

COOKIE = "__Host-tt-pilot"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
ASSETS = Path(__file__).with_name("web")
SESSION = 1800


def digest(token):
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise PermissionError
    return sha256(token.encode("ascii")).digest()


class Pilot:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = path, clock
        with self.tx() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS pilot_member (
                id TEXT PRIMARY KEY, expires INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0,
                telegram INTEGER UNIQUE, requested INTEGER);
              CREATE TABLE IF NOT EXISTS pilot_invite (
                digest BLOB PRIMARY KEY, member TEXT NOT NULL UNIQUE REFERENCES pilot_member(id),
                expires INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS pilot_session (
                digest BLOB PRIMARY KEY, member TEXT NOT NULL REFERENCES pilot_member(id),
                channel TEXT NOT NULL CHECK(channel IN ('web','mini')), expires INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS pilot_launch (nonce BLOB PRIMARY KEY, expires INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS pilot_review (
                member TEXT PRIMARY KEY REFERENCES pilot_member(id), ticket TEXT NOT NULL UNIQUE,
                decision TEXT NOT NULL CHECK(decision IN ('pending','approved','retry')));
              INSERT OR IGNORE INTO pilot_review(member,ticket,decision)
                SELECT id,lower(hex(randomblob(16))),'pending' FROM pilot_member
                WHERE requested IS NOT NULL AND NOT revoked;
            """)

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def invite(self, days=7, telegram=None):
        if type(days) is not int or not 1 <= days <= 30:
            raise ValueError("use 1–30 days")
        if telegram is not None and (type(telegram) is not int or not 0 < telegram < 2**52):
            raise ValueError("use a verified numeric Telegram user ID")
        now = int(self.clock())
        member, token = secrets.token_hex(12), secrets.token_urlsafe(32)
        with self.tx() as db:
            db.execute("INSERT INTO pilot_member(id,expires,telegram) VALUES(?,?,?)",
                       (member, now + 86400 * days, telegram))
            db.execute("INSERT INTO pilot_invite VALUES(?,?,?)", (digest(token), member, now + 900))
        return member, token

    def reissue(self, member):
        with self.tx() as db:
            now = int(self.clock())
            if not db.execute("SELECT 1 FROM pilot_member WHERE id=? AND expires>? AND NOT revoked",
                              (member, now)).fetchone():
                raise ValueError("inactive member")
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM pilot_invite WHERE member=?", (member,))
            db.execute("INSERT INTO pilot_invite VALUES(?,?,?)", (digest(token), member, now+900))
            return token

    def revoke(self, member):
        with self.tx() as db:
            cur = db.execute("UPDATE pilot_member SET revoked=1,requested=NULL WHERE id=?", (member,))
            if not cur.rowcount:
                raise ValueError("unknown member")
            for table in ("pilot_invite", "pilot_session", "pilot_review"):
                db.execute("DELETE FROM " + table + " WHERE member=?", (member,))

    def enter(self, channel, value, bot_secret=None):
        now = int(self.clock())
        if channel == "mini":
            if not bot_secret:
                raise RuntimeError("no bot configured")
            try:
                uid, nonce = verify_init_data(value, bot_secret, datetime.fromtimestamp(now, timezone.utc))
            except (TypeError, ValueError, RecursionError):
                raise PermissionError from None
        elif channel != "web":
            raise ValueError("unknown channel")
        with self.tx() as db:
            db.execute("DELETE FROM pilot_session WHERE expires<=?", (now,))
            if channel == "web":
                hashed = digest(value)
                row = db.execute("""SELECT m.id,m.expires FROM pilot_invite i JOIN pilot_member m
                      ON m.id=i.member WHERE i.digest=? AND i.expires>? AND m.expires>? AND NOT m.revoked""",
                      (hashed, now, now)).fetchone()
                if not row:
                    raise PermissionError
                db.execute("DELETE FROM pilot_invite WHERE digest=?", (hashed,))
            else:
                row = db.execute("SELECT id,expires FROM pilot_member WHERE telegram=? AND expires>? AND NOT revoked",
                                 (uid, now)).fetchone()
                if not row:
                    raise PermissionError
                db.execute("DELETE FROM pilot_launch WHERE expires<=?", (now,))
                if not db.execute("INSERT OR IGNORE INTO pilot_launch VALUES(?,?)", (nonce, now+300)).rowcount:
                    raise PermissionError
            token = secrets.token_urlsafe(32)
            db.execute("INSERT INTO pilot_session VALUES(?,?,?,?)",
                       (digest(token), row[0], channel, min(row[1], now+SESSION)))
            return token

    def action(self, channel, token, action):
        key, now = digest(token), int(self.clock())
        with self.tx() as db:
            row = db.execute("""SELECT m.id,m.expires,m.requested FROM pilot_member m JOIN pilot_session s
                ON s.member=m.id WHERE s.digest=? AND s.channel=? AND s.expires>? AND m.expires>?
                AND NOT m.revoked""", (key, channel, now, now)).fetchone()
            if not row:
                raise PermissionError
            member, expires, requested = row
            review = db.execute("SELECT decision FROM pilot_review WHERE member=?", (member,)).fetchone()
            decision = review[0] if review else None
            if action == "request" and decision in (None, "retry"):
                requested, decision = now, "pending"
                db.execute("UPDATE pilot_member SET requested=? WHERE id=?", (now, member))
                db.execute("INSERT OR REPLACE INTO pilot_review VALUES(?,?,?)",
                           (member, secrets.token_hex(16), decision))
            elif action == "cancel":
                requested, decision = None, None
                db.execute("UPDATE pilot_member SET requested=NULL WHERE id=?", (member,))
                db.execute("DELETE FROM pilot_review WHERE member=?", (member,))
            elif action == "logout":
                db.execute("DELETE FROM pilot_session WHERE digest=?", (key,))
                return {}
            elif action not in ("status", "request"):
                raise ValueError("unknown action")
            return {"expires": expires, "requested": requested is not None, "review": decision}

    def pending_requests(self):
        with self.tx() as db:
            return db.execute("""SELECT r.ticket,m.id,m.requested FROM pilot_review r JOIN pilot_member m
              ON m.id=r.member WHERE r.decision='pending' AND m.requested IS NOT NULL AND m.expires>?
              AND NOT m.revoked ORDER BY m.requested,m.id""", (int(self.clock()),)).fetchall()

    def pending(self):
        return [(member, requested) for _, member, requested in self.pending_requests()]

    def decide(self, ticket, decision):
        # The ticket refers to one submission, not the membership. An old operator
        # view must never decide a replacement request after a cancellation.
        if not isinstance(ticket,str) or not re.fullmatch(r"[a-f0-9]{32}",ticket):
            raise ValueError("invalid ticket")
        if decision not in ("approved", "retry"):
            raise ValueError("invalid decision")
        with self.tx() as db:
            row=db.execute("""SELECT r.decision FROM pilot_review r JOIN pilot_member m ON m.id=r.member
               WHERE r.ticket=? AND m.requested IS NOT NULL AND NOT m.revoked AND m.expires>?""",
               (ticket,int(self.clock()))).fetchone()
            if not row or row[0] not in ("pending",decision):
                raise ValueError("request is no longer pending")
            if row[0] != decision:
                db.execute("UPDATE pilot_review SET decision=? WHERE ticket=?", (decision,ticket))


def origin_parts(origin):
    v = urlsplit(origin)
    if (v.scheme != "https" or not v.hostname or v.username is not None or v.password is not None
            or v.path or v.query or v.fragment or v.geturl() != origin
            or not re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?", v.netloc) or v.port == 0):
        raise ValueError("supply one canonical HTTPS origin without a trailing slash")
    return v


def make_pilot(pilot, origin, bot_secret=None):
    host = origin_parts(origin).netloc

    def app(env, start):
        path, method = env.get("PATH_INFO", ""), env.get("REQUEST_METHOD", "")
        mini_page = path == "/pilot/mini"

        def reply(status, obj, mime="application/json; charset=utf-8", extra=()):
            data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            policy = ("default-src 'none'; script-src 'self'" + (" https://telegram.org" if mini_page else "") +
                      "; style-src 'self'; connect-src 'self'; img-src 'self'; form-action 'none'; "
                      "base-uri 'none'; frame-ancestors " + ("https://web.telegram.org" if mini_page else "'none'"))
            start(status, [("Content-Type", mime), ("Content-Length", str(len(data))), ("Cache-Control","no-store"),
                           ("Referrer-Policy","no-referrer"), ("X-Content-Type-Options","nosniff"),
                           ("X-Robots-Tag","noindex, nofollow"), ("Content-Security-Policy",policy),
                           *extra])
            return [data]

        if env.get("wsgi.url_scheme") != "https" or env.get("HTTP_HOST") != host:
            return reply("403 Forbidden", {"error":"origin"})
        if env.get("QUERY_STRING"):
            return reply("404 Not Found", {})
        try:
            if path in ("/pilot/", "/pilot/mini"):
                if method != "GET":
                    return reply("405 Method Not Allowed", {}, extra=[("Allow","GET")])
                template = (ASSETS/"pilot.html").read_text()
                sdk = '<script src="https://telegram.org/js/telegram-web-app.js"></script>' if mini_page else ""
                data = template.replace("<!--SDK-->", sdk).replace("CHANNEL", "mini" if mini_page else "web")
                return reply("200 OK",data.encode(),"text/html; charset=utf-8")
            if path in ("/pilot/pilot.css", "/pilot/pilot.js"):
                if method != "GET":
                    return reply("405 Method Not Allowed", {}, extra=[("Allow","GET")])
                name = path.split("/")[-1]
                return reply("200 OK",(ASSETS/name).read_bytes(),
                             "text/css" if name.endswith("css") else "application/javascript")
            match = re.fullmatch(r"/pilot/api/(web|mini)/(enter|status|request|cancel|logout)",path)
            if not match:
                return reply("404 Not Found", {})
            channel, action = match.groups()
            allowed = "GET" if action=="status" else "POST"
            if method != allowed:
                return reply("405 Method Not Allowed", {}, extra=[("Allow",allowed)])
            body = {}
            if method == "POST":
                if env.get("HTTP_ORIGIN") != origin:
                    raise PermissionError
                if env.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
                    return reply("415 Unsupported Media Type", {})
                n = int(env.get("CONTENT_LENGTH") or "0")
                if not 0<n<=12288:
                    return reply("400 Bad Request",{})
                raw = env["wsgi.input"].read(n)
                if len(raw) != n:
                    raise ValueError
                body=json.loads(raw, object_pairs_hook=unique_object)
                keys = ({"invite"} if channel=="web" else {"initData"}) if action=="enter" else set()
                if not isinstance(body,dict) or set(body)!=keys:
                    raise ValueError
            extra=[]
            def cookie(value, age):
                return ("Set-Cookie",f"{COOKIE}={value}; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age={age}")
            if action=="enter":
                token=pilot.enter(channel,body["invite" if channel=="web" else "initData"],bot_secret)
                if channel=="mini":
                    return reply("200 OK",{"token":token})
                return reply("200 OK",{},extra=[cookie(token, SESSION)])
            if channel=="mini":
                h=env.get("HTTP_AUTHORIZATION","")
                token=h[7:] if h.startswith("Bearer ") else ""
            else:
                jar=SimpleCookie()
                jar.load(env.get("HTTP_COOKIE",""))
                token=jar[COOKIE].value if COOKIE in jar else ""
            result=pilot.action(channel,token,action)
            if action=="logout" and channel=="web":
                extra=[cookie("",0)]
            return reply("200 OK",result,extra=extra)
        except PermissionError:
            return reply("403 Forbidden",{"error":"access_denied"})
        except (ValueError,TypeError,CookieError,RecursionError,UnicodeError):
            return reply("400 Bad Request",{"error":"invalid"})
        except (OSError, sqlite3.Error, RuntimeError):
            return reply("503 Service Unavailable",{"error":"unavailable"})
    return app


class LoopbackServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Quiet(WSGIRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def log_message(self, fmt, *args):
        pass


def private_dir(path):
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    st=path.stat()
    if path.is_symlink() or st.st_uid!=os.geteuid() or st.st_mode & 0o077:
        raise ValueError("use an owner-only private state directory")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir",required=True,type=Path)
    sub=parser.add_subparsers(dest="cmd",required=True)
    invite=sub.add_parser("invite")
    invite.add_argument("--days",type=int,default=7)
    invite.add_argument("--verified-telegram-id",type=int)
    for name in ("reissue","revoke"):
        sub.add_parser(name).add_argument("member")
    sub.add_parser("pending")
    review=sub.add_parser("review")
    review.add_argument("ticket")
    review.add_argument("decision",choices=("approved","retry"))
    serve=sub.add_parser("serve")
    for name in ("origin","cert","key"):
        serve.add_argument("--"+name,required=True)
    serve.add_argument("--port",type=int,default=8443)
    serve.add_argument("--bot-token-file",type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    private_dir(args.state_dir)
    pilot=Pilot(args.state_dir/"private-pilot.sqlite")
    if args.cmd=="invite":
        member,token=pilot.invite(args.days,args.verified_telegram_id)
        print("member:",member,"\none-time invitation (15 minutes):",token)
    elif args.cmd=="reissue":
        print(pilot.reissue(args.member))
    elif args.cmd=="revoke":
        pilot.revoke(args.member)
    elif args.cmd=="pending":
        for ticket,member,ts in pilot.pending_requests():
            print(ticket, member, datetime.fromtimestamp(ts, timezone.utc).isoformat())
    elif args.cmd=="review":
        pilot.decide(args.ticket,args.decision)
        print("Decision recorded; no VPN profile or payment was created.")
    elif args.cmd=="serve":
        token=None
        if args.bot_token_file:
            st=args.bot_token_file.stat()
            if args.bot_token_file.is_symlink() or st.st_mode&0o077 or st.st_uid!=os.geteuid():
                raise ValueError("bot token file must be private")
            token=args.bot_token_file.read_bytes().strip()
            if len(token)<16:
                raise ValueError("invalid bot token file")
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version=ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(args.cert,args.key)
        with make_server("127.0.0.1",args.port,make_pilot(pilot,args.origin,token),server_class=LoopbackServer,handler_class=Quiet) as server:
            server.socket=context.wrap_socket(server.socket,server_side=True,do_handshake_on_connect=False)
            server.base_environ["HTTPS"]="on"
            server.serve_forever()


if __name__=="__main__":
    main()
