"""One ordered HTTPS conversation with a disposable emulator. No public routes."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import ssl
import sys
from threading import Event, Lock, Thread

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "billing"))
from store_demo import ACCOUNT, Trial
from storefront import Buyer

PROBE_PATH = "/?format=json"


def renewed_terms(path, plan):
    # Only the demo ledger's clock advances. Never adjust the device clock.
    now = datetime.now(timezone.utc) - timedelta(days=31)
    trial = Trial(path, lambda: now)
    ends = []
    for revision, code in enumerate(("d30", plan)):
        trial.begin(trial.store.create(Buyer(ACCOUNT), code, f"renewal-fixture-{revision}", revision))
        if trial.verify() != "confirmed":
            raise RuntimeError("Demo activation failed")
        state = trial.store.ledger.account_state(ACCOUNT)
        if state.revision != revision + 1 or state.provisioning_pending:
            raise RuntimeError("Unconfirmed demo term")
        ends.append(int(state.expires_at.timestamp()))
        now += timedelta(days=31)
    return ends


def profile(name):
    return json.dumps({"remarks": name, "outbounds": [{
        "protocol": "hysteria",
        "settings": {"address": name.lower() + ".invalid", "port": 443, "version": 2},
        "streamSettings": {"network": "hysteria", "security": "tls",
                           "hysteriaSettings": {"version": 2, "auth": "synthetic"},
                           "tlsSettings": {"serverName": name.lower() + ".invalid", "alpn": ["h3"]}}
    }]}).encode()


class Scenario:
    steps = (("/fixture", "empty"), ("/second", "automatic"),
             ("/fixture", "background"), ("/first", "Obsolete"),
             ("/first", "Delta"), ("/second", "manual"),
             ("/fixture", "stopped"), ("/second", "unavailable"),
             ("/fixture", "offline"), ("/second", "Epsilon"), ("/fixture", "complete"),
             (PROBE_PATH, "probe"), (PROBE_PATH, "probe_retry"))

    def __init__(self, directory):
        self.lock = Lock()
        self.index = 0
        self.failed = Event()
        self.retry_ready = Event()
        self.started = {k: Event() for k in ("automatic", "manual", "probe")}
        self.closed = {k: Event() for k in self.started}
        self.seed = json.loads((HERE.parent / "profiles-0.14.3.json").read_text())
        self.seed.update(autoProbe=False, autoRecovery=False)
        groups = self.seed["subscriptions"]
        groups.append(deepcopy(groups[1]))
        self.terms = []
        for i, path in enumerate(("first", "second", "hidden")):
            source = groups[i]["source"]
            source.update(url="https://127.0.0.1/" + path, title="Group " + str(i),
                          autoRefresh=i == 1)
            if i < 2:
                old, new = renewed_terms(directory / (path + ".db"), ("d30", "d90")[i])
                source["usage"]["expire"] = old
                self.terms.append(new)
            else:
                source["usage"]["expire"] = self.terms[1]

    def next_step(self, path):
        with self.lock:
            if self.index >= len(self.steps) or path != self.steps[self.index][0]:
                self.failed.set()
                raise ValueError("Unexpected provider request")
            step = self.steps[self.index][1]
            if step == "Delta" and not self.retry_ready.is_set():
                self.failed.set()
                raise ValueError("Unexpected retry before user confirmation")
            if step == "probe_retry" and not self.closed["probe"].is_set():
                self.failed.set()
                raise ValueError("Previous check still open")
            self.index += 1
            return step

    def verify(self):
        if self.failed.is_set() or self.index != len(self.steps) or not all(
                event.is_set() for event in self.closed.values()):
            raise RuntimeError("Provider did not observe the expected refreshes and cancellations")


class Provider(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        self.scenario.failed.set()  # Never log HTTP exceptions, request lines or bodies.


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 8

    def log_message(self, *args):
        pass

    def do_GET(self):
        s = self.server.scenario
        host = "api64.ipify.org" if self.path == PROBE_PATH else "127.0.0.1"
        if self.headers.get("Host") not in {host, host + ":443"} or any(
                h in self.headers for h in ("Authorization", "Cookie", "Proxy-Authorization")):
            s.failed.set()
            return self.send_error(400)
        step = s.next_step(self.path)
        stall = step in s.started
        # A failed provider may still return valid-looking data and a new
        # expiry. Neither is authoritative without a successful response.
        self.send_response(503 if step == "unavailable" else 200)
        if self.path == "/fixture":
            body = json.dumps(dict(phase=step, seed=s.seed, terms=s.terms)).encode()
        elif self.path == PROBE_PATH:
            body = json.dumps({"ip": "203.0.113.1" if stall else "203.0.113.2"}).encode()
        else:
            body = profile("Partial" if stall else step)
            expiry = s.terms[int(self.path == "/second")]
            self.send_header("Subscription-Userinfo",
                             f"upload=1; download=2; total=50; expire={expiry}")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body) + (200 if stall else 0)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        if stall:
            # Leave a syntactically valid but incomplete transfer pending.
            # Require a disconnect before the client's own 12 s or 25 s timeout.
            s.started[step].set()
            self.connection.settimeout(9 if step == "probe" else 19)
            try:
                if self.connection.recv(1):
                    raise ValueError("Unexpected client data")
            except ConnectionResetError:
                pass
            s.closed[step].set()


@contextmanager
def serve(scenario, cert, key):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    with Provider(("127.0.0.1", 0), Handler) as server:
        server.scenario = scenario
        # A cancelled connection can arrive before ClientHello. Handshake
        # on first read in the bounded worker, never in the accept loop.
        server.socket = ctx.wrap_socket(server.socket, server_side=True,
                                        do_handshake_on_connect=False)
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()
