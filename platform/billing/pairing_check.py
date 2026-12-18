"""Exercise the actual Dart transport and library against temporary WSGI state."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from wsgiref.simple_server import make_server

from feed_pairing import FeedPairing
from gateway_catalog import Node
from staging_check import QuietRequest
from store_api import respond
from store_demo import ACCOUNT, USER, Trial
from storefront import Buyer


def check(dart):
    with TemporaryDirectory() as tmp:
        now = datetime.now(timezone.utc)
        demo = Trial(Path(tmp) / "trial.db", lambda: now)
        demo.begin(demo.store.create(Buyer(ACCOUNT, USER), "d30", "synthetic_checkout_1", 0))
        assert demo.verify() == "confirmed"
        requests = []

        def bridge(env, start):
            nonlocal now
            path = env["PATH_INFO"]
            if env.get("QUERY_STRING") or path not in ("/v1/device/exchange", "/v1/me/feed"):
                requests.append("unexpected")
                return respond(start, "403 Forbidden", {})
            requests.append(path)
            if path == "/v1/me/feed" and len(requests) == 3:
                if mode == "renewed":
                    now = demo.store.ledger.account_state(ACCOUNT).expires_at
                    demo.begin(demo.store.create(Buyer(ACCOUNT), "d30", "synthetic_checkout_2", 1))
                    assert demo.verify() == "confirmed"
                if mode == "revoked":
                    demo.sessions.revoke(ACCOUNT, handle)
                if mode == "offline":
                    return respond(start, "503 Service Unavailable", {})
                if mode == "redirect":
                    return respond(start, "302 Found", {}, extra=[("Location", "/blocked")])
                if mode == "changed":
                    demo.inventory = lambda: Trial.inventory(demo)[:1]
                if mode in ("lost_capacity", "reranked"):
                    samples = Trial.inventory(demo)
                    now += timedelta(seconds=1)
                    if mode == "reranked":
                        samples.append(Node("ams", 80, True, now))
                    else:
                        samples.extend([Node("ams", 85, True, now), Node("fra", 20, False, now)])
                    demo.inventory = lambda: samples
                if mode == "malformed":
                    return respond(start, "200 OK", b"untrusted", "text/plain",
                                   [("Subscription-Userinfo", "expire=253402300799")])
            return demo(env, start)

        with make_server("127.0.0.1", 38740, bridge, handler_class=QuietRequest) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                for mode in ("success", "replay", "expired", "cancel", "revoked",
                             "offline", "changed", "redirect", "malformed", "lost_capacity",
                             "reranked", "renewed"):
                    requests.clear()
                    demo.inventory = lambda: Trial.inventory(demo)
                    if mode == "renewed":
                        now = demo.store.ledger.account_state(ACCOUNT).expires_at - timedelta(seconds=30)
                    if mode != "replay":
                        handle, session = demo.sessions.issue(ACCOUNT)
                        code = FeedPairing(demo.sessions).issue(session)["code"]
                    if mode == "expired":
                        now += timedelta(minutes=2)
                    script = Path(__file__).resolve().parents[1] / "compatibility/pairing_check.dart"
                    subprocess.run([dart, str(script), mode],
                                   input="TT-" + code + "\n", text=True, timeout=30, check=True)
                    reads = 0 if mode in ("replay", "expired") else 1 if mode == "cancel" else 2
                    assert requests == ["/v1/device/exchange"] + ["/v1/me/feed"] * reads
                    print("Dart pairing passed", mode, flush=True)
            finally:
                server.shutdown()


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv) > 1 else "dart")
