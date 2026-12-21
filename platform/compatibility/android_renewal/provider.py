"""One ordered HTTPS conversation with a disposable emulator. No public routes."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import ssl
import sys
from threading import Event, Lock, Thread
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "billing"))
from store_demo import ACCOUNT, Trial
from storefront import Buyer

PROBE_PATH = "/?format=json"


class Cabinet:
    """Keep the original demo ledger open for a second, interactive renewal."""

    def __init__(self, path, start, channel, days, region, label):
        self.channel, self.days = channel, days
        self.now = start - timedelta(days=31)
        self.trial = Trial(path, lambda: self.now)
        inventory = self.trial.inventory
        self.trial.inventory = lambda: [n for n in inventory() if n.region == region]
        self.expected = f"hy2://synthetic@{region}.invalid:443#{quote(label)}".encode()
        self._session = None
        self.terms = []
        for revision, code in enumerate(("d30", f"d{days}")):
            self.trial.begin(self.trial.store.create(
                Buyer(ACCOUNT), code, f"renewal-fixture-{revision}", revision))
            if self.trial.verify() != "confirmed":
                raise RuntimeError("Demo activation failed")
            state = self.trial.store.ledger.account_state(ACCOUNT)
            if state.revision != revision + 1 or state.provisioning_pending:
                raise RuntimeError("Unconfirmed demo term")
            self.terms.append(int(state.expires_at.timestamp()))
            self.now = start

    def _request(self, path, data=None):
        # In-process WSGI only. No account route, session or checkout ID is
        # sent to the device. Never include request or response data in errors.
        payload = json.dumps(data).encode() if data is not None else b""
        env = {"PATH_INFO": path, "REQUEST_METHOD": "POST" if data is not None else "GET",
               "SERVER_PORT": "38741", "REMOTE_ADDR": "127.0.0.1", "HTTP_HOST": "127.0.0.1:38741",
               "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(payload)),
               "wsgi.input": BytesIO(payload)}
        if self._session:
            env["HTTP_AUTHORIZATION"] = "Bearer " + self._session
        reply = []
        body = b"".join(self.trial(env, lambda status, headers: reply.append(
            (int(status[:3]), dict(headers)))))
        (status, headers), = reply
        if headers.get("Cache-Control") != "no-store" or headers.get("X-TT-VPN-Mode") != "demo":
            raise RuntimeError("Unexpected cabinet response")
        return status, headers, body

    def _json(self, path, data=None):
        status, _, body = self._request(path, data)
        if status != 200:
            raise RuntimeError("Cabinet operation failed")
        return json.loads(body)

    def _state(self, expected, revision, deadline):
        info = self._json("/v1/me/store")
        if (info["channel"] != self.channel or info["state"] != expected or
                info["revision"] != revision or
                datetime.fromisoformat(info["expires_at"]) != deadline):
            raise RuntimeError("Unexpected cabinet term or channel")

    def advance(self):
        # Stop one day before the Mini App term expires in each round.
        self.now += timedelta(days=89 if len(self.terms) == 2 else 90)
        self._session = None
        login = self._json("/sample/session", {"channel": self.channel})
        if self.channel == "mini":
            login = self._json("/v1/mini/session", login)
        self._session = login["token"]
        end = datetime.fromtimestamp(self.terms[-1], timezone.utc)
        self._state("expired" if self.channel == "web" else "active", len(self.terms), end)
        # A renewal before expiry must keep the remaining day.
        self.deadline = max(end, self.now) + timedelta(days=self.days)

    def order(self):
        revision = len(self.terms)
        request = {"code": f"d{self.days}", "request": f"fixture-live-renewal-{revision}",
                   "revision": revision}
        first = self._json("/v1/me/checkout", request)
        if not first.get("id") or self._json("/v1/me/checkout", request) != first:
            raise RuntimeError("Checkout was not idempotent")
        self._state("pending_activation", revision + 1, self.deadline)

    def activate(self):
        if self.trial.verify() != "confirmed" or self.trial.verify() != "idle":
            raise RuntimeError("Expected exactly one activation")
        self._state("active", len(self.terms) + 1, self.deadline)
        self.terms.append(int(self.deadline.timestamp()))
        return self.terms[-1]

    def feed(self, pending):
        status, headers, body = self._request("/v1/me/feed")
        usage = headers.get("Subscription-Userinfo")
        if pending:
            self._state("pending_activation", len(self.terms) + 1, self.deadline)
            if status != 403 or usage is not None or json.loads(body) != {"error": "access_denied"}:
                raise RuntimeError("Unconfirmed feed was not withheld")
        elif (status != 200 or body != self.expected or
              usage != f"expire={int(self.deadline.timestamp())}"):
            raise RuntimeError("Unexpected activated feed")
        return status, usage, body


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
             (PROBE_PATH, "probe"), (PROBE_PATH, "probe_retry"),
             ("/fixture", "due"), ("/second", "due_auto"),
             ("/first", "pending_web"), ("/second", "pending_mini"),
             ("/fixture", "pending"), ("/first", "active_web"), ("/second", "active_mini"),
             ("/fixture", "renewed"), ("/fixture", "returning"),
             ("/second", "pending_auto"), ("/first", "active_again_web"),
             ("/second", "pending_again_mini"), ("/fixture", "web_only"),
             ("/second", "active_again_mini"), ("/fixture", "both_again"),
             ("/new", "import_stop"), ("/new", "import_background"),
             ("/fixture", "both_again"), ("/new", "Zeta"), ("/fixture", "imported"))

    def __init__(self, directory):
        self.lock = Lock()
        self.index = 0
        self.failed = Event()
        self.retry_ready = Event()
        self.started = {k: Event() for k in ("automatic", "manual", "probe", "import_stop", "import_background")}
        self.closed = {k: Event() for k in self.started}
        self.seed = json.loads((HERE.parent / "profiles-0.14.3.json").read_text())
        self.seed.update(autoProbe=False, autoRecovery=False)
        groups = self.seed["subscriptions"]
        groups.append(deepcopy(groups[1]))
        start = datetime.now(timezone.utc).replace(microsecond=0)
        self.cabinets = [Cabinet(directory / "first.db", start, "web", 30, "ams", "Нидерланды"),
                         Cabinet(directory / "second.db", start, "mini", 90, "fra", "Германия")]
        self.terms = [c.terms[1] for c in self.cabinets]
        self.renewed = []
        self.ordered = False
        self.reordered = False
        for i, path in enumerate(("first", "second", "hidden")):
            source = groups[i]["source"]
            source.update(url="https://127.0.0.1/" + path, title="Group " + str(i),
                          autoRefresh=i == 1)
            if i < 2:
                source["usage"]["expire"] = self.cabinets[i].terms[0]
            else:
                source["usage"]["expire"] = int((start + timedelta(days=365)).timestamp())

    def _waiting_for(self, step):
        return self.index < len(self.steps) and self.steps[self.index][1] == step

    def order(self):
        with self.lock:
            if self.ordered or not self._waiting_for("pending_web"):
                raise RuntimeError("Order outside the filtered renewal")
            for cabinet in self.cabinets:
                cabinet.order()
            self.ordered = True

    def activate(self):
        with self.lock:
            if not self.ordered or self.renewed or not self._waiting_for("active_web"):
                raise RuntimeError("Activation outside the filtered renewal")
            self.renewed = [cabinet.activate() for cabinet in self.cabinets]

    def reorder(self):
        with self.lock:
            if self.reordered or len(self.renewed) != 2 or not self._waiting_for("returning"):
                raise RuntimeError("Unexpected second renewal")
            for cabinet in self.cabinets:
                cabinet.advance()
                cabinet.order()
            self.reordered = True

    def activate_next(self, channel):
        with self.lock:
            i = ("web", "mini").index(channel)
            cabinet = self.cabinets[i]
            if (not self.reordered or len(cabinet.terms) != 3 or
                    not self._waiting_for("active_again_" + channel)):
                raise RuntimeError("Activation outside its own retry window")
            self.renewed[i] = cabinet.activate()

    def next_step(self, path):
        with self.lock:
            if self.index >= len(self.steps) or path != self.steps[self.index][0]:
                self.failed.set()
                raise ValueError("Unexpected provider request")
            step = self.steps[self.index][1]
            if step == "due":
                for cabinet in self.cabinets:
                    cabinet.advance()
            if ((step == "returning" and not self.reordered) or
                    (step.startswith("active_again_") and
                     len(self.cabinets[int(path == "/second")].terms) != 4) or
                    (step.startswith("pending_") and not self.ordered) or
                    (step.startswith("active_") and not self.renewed)):
                self.failed.set()
                raise ValueError("Renewal request before user action")
            if step == "Delta" and not self.retry_ready.is_set():
                self.failed.set()
                raise ValueError("Unexpected retry before user confirmation")
            if step == "probe_retry" and not self.closed["probe"].is_set():
                self.failed.set()
                raise ValueError("Previous check still open")
            previous = self.steps[self.index - 1][1] if self.index else ""
            if previous.startswith("import_") and not self.closed[previous].is_set():
                self.failed.set()
                raise ValueError("Previous import still open")
            self.index += 1
            return step

    def verify(self):
        if (self.failed.is_set() or self.index != len(self.steps) or
                not all(len(c.terms) == 4 for c in self.cabinets) or
                not all(event.is_set() for event in self.closed.values())):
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
        status = 503 if step in ("unavailable", "due_auto") else 200
        usage = None
        if self.path == "/fixture":
            body = json.dumps(dict(phase=step, seed=s.seed, terms=s.terms, renewed=s.renewed)).encode()
        elif self.path == PROBE_PATH:
            body = json.dumps({"ip": "203.0.113.1" if stall else "203.0.113.2"}).encode()
        elif step == "due_auto":
            # The time shift makes the second source due for an automatic
            # attempt. Keep the two original terms until explicit refresh.
            body = b"{}"
        elif step.startswith(("pending_", "active_")):
            cabinet = s.cabinets[int(self.path == "/second")]
            status, usage, body = cabinet.feed(step.startswith("pending_"))
        else:
            body = profile("Partial" if stall else step)
            expiry = s.renewed[1] if self.path == "/new" else s.terms[int(self.path == "/second")]
            usage = f"upload=1; download=2; total=50; expire={expiry}"
        self.send_response(status)
        if usage is not None:
            self.send_header("Subscription-Userinfo", usage)
        self.send_header("Content-Type", "text/plain" if step.startswith("active_") else "application/json")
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
