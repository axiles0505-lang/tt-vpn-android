"""Disposable test shop. No payment transport or external services."""
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode
from wsgiref.simple_server import make_server

from activation_queue import ActivationQueue
from demo_cabinet import load_brand, WEB
from device_sessions import DeviceSessions
from gateway_catalog import Node
from mini_auth import MiniAuth
from remnawave_adapter import GatewayBinding
from sqlite_ledger import SQLiteLedger
from staging_check import QuietRequest
from telegram_events import BotEvents
from store_api import make_store_api, body, respond
from storefront import Store, stars_invoice
from subscription_api import make_subscription_api

ACCOUNT = "synthetic-store"
USER = 777000001
STATIC = {"/": ("store.html", "text/html; charset=utf-8"),
          "/mini": ("store.html", "text/html; charset=utf-8"),
          "/store.css": ("store.css", "text/css; charset=utf-8"),
          "/shop.js": ("shop.js", "text/javascript; charset=utf-8"),
          "/store.js": ("store.js", "text/javascript; charset=utf-8"),
          "/brand.webp": (None, "image/webp")}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; "
          "img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
          "frame-ancestors 'none'")


def demo_response(start):
    def reply(status, headers, exc_info=None):
        marked = [*headers, ("X-TT-VPN-Mode", "demo"),
                  ("X-Robots-Tag", "noindex, nofollow")]
        if exc_info is None:
            return start(status, marked)
        return start(status, marked, exc_info)
    return reply


class Trial:
    def __init__(self, path, clock=lambda: datetime.now(timezone.utc)):
        self.clock = clock
        self.secret = secrets.token_bytes(32)
        ledger = SQLiteLedger(path)
        self.store = Store(ledger, clock)
        self.delivery = secrets.token_urlsafe(32)
        self.bot = BotEvents(self.store, self.delivery)
        self.queue = ActivationQueue(ledger)
        self.queue.bind(GatewayBinding(ACCOUNT, 1, "demo"))
        self.sessions = DeviceSessions(ledger, clock, 20)
        self.auth = MiniAuth(ledger, self.sessions, self.secret)
        self.auth.bind_verified(ACCOUNT, USER)
        self.api = make_store_api(self.store, self.auth, lambda: self.inventory(), self.begin)
        self.status = make_subscription_api(ledger, self.sessions.resolve, clock)

    def launch(self, user=USER):
        fields = {"user": json.dumps({"id": user}), "auth_date": str(int(self.clock().timestamp())),
                  "query_id": secrets.token_hex(16)}
        data = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
        derived = hmac.new(b"WebAppData", self.secret, hashlib.sha256).digest()
        fields["hash"] = hmac.new(derived, data.encode(), hashlib.sha256).hexdigest()
        return urlencode(fields)

    def inventory(self):
        return [Node("ams", 32, True, self.clock()), Node("fra", 47, True, self.clock())]

    def begin(self, ticket):
        # The local user action requests only a plan. All receipts are synthesized here.
        if ticket.buyer.channel == "mini":
            invoice = stars_invoice(ticket)
            fields = {"currency": invoice["currency"], "total_amount": invoice["prices"][0]["amount"],
                      "invoice_payload": invoice["payload"]}
            reply = self.bot.handle(self.delivery, json.dumps({"update_id": 1, "pre_checkout_query":
                {"from": {"id": USER}, "id": ticket.id, **fields}}).encode())
            if not reply["ok"]:
                raise ValueError("Test order rejected")
            outcome = self.bot.handle(self.delivery, json.dumps({"update_id": 2, "message": {
                "chat": {"type": "private", "id": USER}, "from": {"id": USER},
                "successful_payment": {**fields, "telegram_payment_charge_id": ticket.id}}}).encode())
            if outcome["state"] != "recorded":
                raise ValueError("Test order needs review")
        else:
            def fixture(key):
                return {"id": key, "order": ticket.id, "amount_minor": ticket.plan.amount_minor,
                        "currency": "RUB", "status": "succeeded", "refunded": False,
                        "merchant": "example"}
            self.store.web_receipt(ticket.id, fixture, "example")

    def verify(self):
        def read_panel(_):
            state = self.store.ledger.account_state(ACCOUNT)
            return {"response": {"username": "demo", "id": 1, "status": "ACTIVE",
                                 "expireAt": state.expires_at.isoformat()}}
        return self.queue.verify_next(read_panel, self.clock)

    def __call__(self, env, start):
        # Bind to loopback only. No cross-origin writes, query parameters or wildcard Host.
        start = demo_response(start)
        host = "127.0.0.1:" + env["SERVER_PORT"]
        if (env.get("REMOTE_ADDR") != "127.0.0.1"
                or any(key in ("HTTP_FORWARDED", "HTTP_VIA", "HTTP_X_REAL_IP")
                       or key.startswith("HTTP_X_FORWARDED_") for key in env)
                or env.get("HTTP_HOST") != host or env.get("QUERY_STRING")
                or env.get("HTTP_ORIGIN", "http://" + host) != "http://" + host
                or env.get("HTTP_SEC_FETCH_SITE") == "cross-site"):
            return respond(start, "403 Forbidden", {"error": "local_only"})
        path = env["PATH_INFO"]
        if path in STATIC and env["REQUEST_METHOD"] == "GET":
            name, mime = STATIC[path]
            asset = load_brand() if name is None else (WEB / name).read_bytes()
            return respond(start, "200 OK", asset, mime, [("Content-Security-Policy", POLICY)])
        if path == "/sample/session" and env["REQUEST_METHOD"] == "POST":
            try:
                channel = body(env, {"channel"})["channel"]
                if channel == "web":
                    return respond(start, "200 OK", {"token": self.sessions.issue(ACCOUNT)[1]})
                if channel == "mini":
                    return respond(start, "200 OK", {"initData": self.launch()})
            except (ValueError, TypeError, RecursionError):
                pass
            return respond(start, "400 Bad Request", {"error": "session"})
        if path == "/v1/me/subscription":
            return self.status(env, start)
        return self.api(env, start)


@contextmanager
def device_bridge(demo):
    """Forward only this listener to the disposable device. Never expose checkout."""
    def device(env, start):
        if (env["PATH_INFO"] not in ("/v1/device/exchange", "/v1/me/feed")
                or "HTTP_ORIGIN" in env):
            return respond(demo_response(start), "403 Forbidden", {"error": "device_only"})
        return demo(env, start)

    with make_server("127.0.0.1", 38740, device, handler_class=QuietRequest) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join(3)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        demo = Trial(Path(tmp) / "trial.db")
        bridge = device_bridge(demo) if sys.argv[1:] == ["--android"] else nullcontext()
        with bridge, make_server("127.0.0.1", 0, demo, handler_class=QuietRequest) as server:
            print(f"TT VPN demo http://127.0.0.1:{server.server_port}/", flush=True)
            server.timeout = 0.3
            while True:
                server.handle_request()
                demo.verify()
