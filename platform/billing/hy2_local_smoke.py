"""Isolated Hysteria 2 data-plane smoke test; no public host or real user input."""
import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import hashlib
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import socketserver
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
import time

from device_recovery import DeviceRecovery
from store_demo import ACCOUNT, Trial
from storefront import Buyer
from trial_peer_revocations import PeerObservation, TrialPeerRevocations

HOST = "127.0.0.1"
DIGEST = "365d2ad2c8c3c5318930ed85f9ed2c204154af4159da327d44253f66fc200115"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def until(fn, reason):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        try:
            result = fn()
            if result:
                return result
        except (ConnectionRefusedError, ConnectionResetError):
            pass
        time.sleep(0.05)
    raise RuntimeError(reason)


@contextmanager
def serve(server):
    worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    with server:
        worker.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            worker.join()


class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            while data := self.request.recv(4096):
                self.request.sendall(data)
        except ConnectionError:
            pass


class EchoServer(socketserver.ThreadingTCPServer):
    daemon_threads = True


def auth_handler(allowed, revoked, denied, lock):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/check":
                return self.send_error(404)
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length < 4096:
                return self.send_error(400)
            token = json.loads(self.rfile.read(length))["auth"]
            with lock:
                identity = allowed.get(token)
                if token in revoked:
                    denied.set()
            result = json.dumps({"ok": identity is not None, "id": identity or ""}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            self.wfile.write(result)

        def log_message(self, *args):
            pass
    return Handler


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def probe(stream):
    data = secrets.token_bytes(29)
    stream.sendall(data)
    returned = b""
    while len(returned) < len(data):
        chunk = stream.recv(len(data) - len(returned))
        require(chunk, "premature end of forwarded stream")
        returned += chunk
    require(returned == data, "payload did not traverse the gateway")


def smoke(binary):
    with binary.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == DIGEST,
                "expected the pinned upstream Linux amd64 executable (see guide)")
    with TemporaryDirectory(prefix="tt-hy2-local-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        trial = Trial(root / "trial.db", lambda: datetime.now(timezone.utc))
        queue = TrialPeerRevocations(trial.sessions)
        recovery = DeviceRecovery(trial.sessions, queue)
        ticket = trial.store.create(Buyer(ACCOUNT), "d30", "local-test-intent-only", 0)
        trial.begin(ticket)
        require(trial.verify() == "confirmed", "synthetic subscription activation failed")
        paid = trial.store.ledger.account_state(ACCOUNT)

        lock, denied = Lock(), Event()
        allowed, revoked = {}, set()
        echo = stack.enter_context(serve(EchoServer((HOST, 0), Echo)))
        auth = stack.enter_context(serve(ThreadingHTTPServer(
            (HOST, 0), auth_handler(allowed, revoked, denied, lock))))
        ports = {echo, auth}

        def private_port(kind=socket.SOCK_STREAM):
            while True:
                with socket.socket(socket.AF_INET, kind) as s:
                    s.bind((HOST, 0))
                    p = s.getsockname()[1]
                if p not in ports:
                    ports.add(p)
                    return p

        gw, api = private_port(socket.SOCK_DGRAM), private_port()
        secret = secrets.token_urlsafe(32)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec",
                        "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", "key.pem", "-out", "cert.pem"], cwd=root,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=10)

        def launch(mode, config):
            path = root / (secrets.token_hex(8) + ".json")
            path.write_text(json.dumps(config), encoding="utf-8")
            # No parent proxy, inherited control credentials, update checks, or persistent home.
            proc = subprocess.Popen([str(binary), "--disable-update-check", "-c", str(path), mode],
                                    cwd=root, env={"HOME": tmp, "PATH": os.defpath},
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
            stack.callback(stop, proc)
            return proc

        launch("server", {
            "listen": f"{HOST}:{gw}", "tls": {"cert": "cert.pem", "key": "key.pem"},
            "auth": {"type": "http", "http": {"url": f"http://{HOST}:{auth}/check"}},
            "trafficStats": {"listen": f"{HOST}:{api}", "secret": secret},
            "acl": {"inline": [f"direct(127.0.0.1, tcp/{echo})", "reject(all)"]},
        })

        def stats(path, body=None):
            h = HTTPConnection(HOST, api, timeout=2)
            try:
                h.request("GET" if body is None else "POST", path,
                          body=None if body is None else json.dumps(body),
                          headers={"Authorization": secret, "Content-Type": "application/json"})
                result = h.getresponse()
                require(200 <= result.status < 300, "gateway statistics request failed")
                data = result.read()
                return json.loads(data) if path == "/online" else None
            finally:
                h.close()

        until(lambda: isinstance(stats("/online"), dict), "local gateway failed to start")

        def client(token):
            p = private_port()
            proc = launch("client", {"server": f"{HOST}:{gw}", "auth": token,
                "tls": {"ca": "cert.pem"}, "fastOpen": False,
                "tcpForwarding": [{"listen": f"{HOST}:{p}", "remote": f"{HOST}:{echo}"}]})
            return proc, p

        def device(handle):
            binding = queue.bind_for_trial(ACCOUNT, handle)
            token = secrets.token_urlsafe(32)
            with lock:
                allowed[token] = binding.peer_id
            proc, port = client(token)
            stream = until(lambda: socket.create_connection((HOST, port), timeout=2),
                           "client did not start its loopback forwarder")
            stack.callback(stream.close)
            probe(stream)
            return binding, token, proc, stream

        lost_handle, _ = trial.sessions.issue(ACCOUNT)
        kept_handle, _ = trial.sessions.issue(ACCOUNT)
        lost, token, old_process, old_stream = device(lost_handle)
        kept, _, _, kept_stream = device(kept_handle)
        live = stats("/online")
        require(live.get(lost.peer_id) == 1 and live.get(kept.peer_id) == 1,
                "expected two distinct authenticated gateway sessions")
        new_handle, _ = recovery.redeem(recovery.issue_for_verified_account(ACCOUNT, lost_handle))

        def disable(peer):
            require(peer == lost.peer_id, "unexpected revocation target")
            with lock:
                require(allowed.pop(token) == peer, "missing old credential")
                revoked.add(token)
            stats("/kick", [peer])

        def observe(peer):
            # Exercise the already-open stream, not just the control API. The
            # test does not assert a disconnect time for a completely idle stream.
            try:
                old_stream.sendall(b"after-revocation")
                require(old_stream.recv(1) == b"", "old stream still carried application data")
            except (ConnectionResetError, BrokenPipeError):
                pass
            until(lambda: peer not in stats("/online"), "old gateway session still online")
            with lock:
                return PeerObservation(peer, peer in allowed.values(), 0)

        require(queue.process_next(disable, observe) == "confirmed", "queue not confirmed")
        try:
            require(old_stream.recv(1) == b"", "old stream remained readable")
        except ConnectionResetError:
            pass  # Timeout is NOT an acceptable disconnect.
        stop(old_process)
        denied.clear()
        rejected, rejected_port = client(token)
        require(denied.wait(5), "gateway never observed the fresh revoked credential")
        require(rejected.wait(5) != 0, "fresh revoked client should exit on authentication failure")
        try:
            with socket.create_connection((HOST, rejected_port), timeout=1):
                raise RuntimeError("fresh revoked client exposed a usable forwarder")
        except ConnectionRefusedError:
            pass
        probe(kept_stream)
        new, _, _, _ = device(new_handle)
        live = stats("/online")
        require(lost.peer_id not in live and live.get(kept.peer_id) == 1 and live.get(new.peer_id) == 1,
                "final online identities do not match")
        require(not queue.pending() and trial.store.ledger.account_state(ACCOUNT) == paid,
                "queue or paid term changed unexpectedly")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path, help="pinned upstream Linux/amd64 binary")
    smoke(parser.parse_args().binary.resolve(strict=True))
    print("PASS loopback Hysteria 2: old stream closed; fresh login rejected; other and replacement work; paid term unchanged")
