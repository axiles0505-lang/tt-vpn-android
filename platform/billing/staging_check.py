"""One-command smoke test of the account API, ledger and activation queue.
Only a temporary loopback HTTP listener and synthetic account are used.
"""
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
from threading import Thread
from wsgiref.simple_server import make_server, WSGIRequestHandler

from activation_queue import ActivationQueue
from device_sessions import DeviceSessions
from remnawave_adapter import GatewayBinding
from renewal import Order, Plan, VerifiedPayment
from sqlite_ledger import SQLiteLedger
from subscription_api import make_subscription_api


class QuietRequest(WSGIRequestHandler):
    def log_message(self, format, *args):
        pass


def smoke():
    now = datetime.now(timezone.utc)

    def clock():
        return now

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "staging.sqlite"
        ledger = SQLiteLedger(path)
        sessions = DeviceSessions(ledger, clock, max_devices=2)
        handle, token = sessions.issue("synthetic")
        app = make_subscription_api(ledger, sessions.resolve, clock)
        reads = []

        with make_server("127.0.0.1", 0, app, handler_class=QuietRequest) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .025}, daemon=True)
            thread.start()

            def expect(expected, status=200):
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    conn.request("GET", "/v1/me/subscription",
                                 headers={"Authorization": "Bearer " + token})
                    response = conn.getresponse()
                    data = json.loads(response.read(16384))
                    if (response.status != status or response.getheader("Cache-Control") != "no-store"
                            or data.get("state", data.get("error")) != expected):
                        raise RuntimeError("Unexpected account response")
                    reads.append(expected)
                finally:
                    conn.close()

            try:
                expect("none")
                ledger.add_order(Order("example", "synthetic", Plan("demo", 30, 100)))
                payment = VerifiedPayment("receipt", "example", 100, "RUB", True)
                state = ledger.apply_verified_payment(payment, now)
                expect("pending_activation")
                reopened = SQLiteLedger(path)
                if reopened.apply_verified_payment(payment, now) != state:
                    raise RuntimeError("Receipt replay changed the term")
                queue = ActivationQueue(reopened)
                queue.bind(GatewayBinding("synthetic", 1, "demo"))

                def panel(_path):
                    return {"response": {"username": "demo", "id": 1, "status": "ACTIVE",
                                         "expireAt": state.expires_at.isoformat()}}

                if queue.verify_next(panel, clock) != "confirmed":
                    raise RuntimeError("Activation did not complete")
                expect("active")
                sessions.revoke("synthetic", handle)
                expect("unauthorized", 401)
                now += timedelta(days=31)
                _, token = sessions.issue("synthetic")
                expect("expired")
            finally:
                server.shutdown()
                thread.join(timeout=3)
        return reads


if __name__ == "__main__":
    print("Local synthetic lifecycle:", ", ".join(smoke()))
