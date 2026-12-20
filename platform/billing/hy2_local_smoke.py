"""Isolated Hysteria 2 data-plane smoke test; no public host or real user input."""
import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
from select import select
import socket
import socketserver
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
import time

from device_recovery import DeviceRecovery
from device_sessions import DeviceSessions
from trial_gateway_keys import TrialGatewayKeys
from store_demo import ACCOUNT, Trial
from storefront import Buyer
from trial_peer_revocations import PeerObservation, TrialPeerRevocations

HOST = "127.0.0.1"
DIGEST = "365d2ad2c8c3c5318930ed85f9ed2c204154af4159da327d44253f66fc200115"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def require_isolation():
    interfaces = [name for _, name in socket.if_nameindex()]
    require(os.geteuid() != 0 and interfaces == ["lo"],
            "expected a non-root worker with loopback only")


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
                with self.server.tally_lock:
                    self.server.app_bytes += len(data)
                    self.server.last_source = self.request
                self.request.sendall(data)
        except ConnectionError:
            pass


class EchoServer(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self, *args):
        self.tally_lock = Lock()
        self.app_bytes = 0
        self.last_source = None
        super().__init__(*args)

    def bytes_seen(self):
        with self.tally_lock:
            return self.app_bytes

    def source_after_echo(self):
        # The clients send their initial probes one at a time. Capture the
        # exact TCP endpoint before the next probe and verify it by pushing
        # back a different payload without any client write.
        with self.tally_lock:
            require(self.last_source is not None, "no destination for the probe")
            return self.last_source


def auth_handler(keys, access, denied):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/check":
                return self.send_error(404)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length < 4096:
                    raise ValueError
                token = json.loads(self.rfile.read(length))["auth"]
            except (ValueError, KeyError, TypeError):
                return self.send_error(400)
            identity = access.admit_for_trial(keys, token)
            if identity is None:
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


def transfer(sender, receiver):
    data = secrets.token_bytes(29)
    sender.sendall(data)
    returned = b""
    while len(returned) < len(data):
        chunk = receiver.recv(len(data) - len(returned))
        require(chunk, "premature end of forwarded stream")
        returned += chunk
    require(returned == data, "payload did not traverse the gateway")


def probe(stream):
    transfer(stream, stream)


def check_revoked_stream(sender, receiver):
    """Require EOF/reset at the client even if the sender already closed."""
    sent = False
    try:
        if sender.fileno() >= 0:
            sender.sendall(secrets.token_bytes(29))
            sent = True
    except (ConnectionResetError, BrokenPipeError):
        pass
    try:
        require(receiver.recv(1) == b"", "old stream still carried application data")
    except ConnectionResetError:
        pass
    return sent


def smoke(binary, idle_seconds=None, *, retry_cleanup=False, expired_login=False,
          server_first=False, sweep_first=False):
    require(not server_first or idle_seconds is not None, "server-first requires an idle window")
    require(not sweep_first or expired_login, "sweep-first requires the expired-login trial")
    with binary.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == DIGEST,
                "expected the pinned upstream Linux amd64 executable (see guide)")
    with TemporaryDirectory(prefix="tt-hy2-local-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        trial = Trial(root / "trial.db", lambda: datetime.now(timezone.utc))
        queue = TrialPeerRevocations(trial.sessions)
        # Admission and the expiry worker share a synthetic clock. The
        # transport, TLS and cabinet sessions always use the real clock.
        admission_time = None
        access = TrialPeerRevocations(DeviceSessions(trial.sessions.ledger,
            lambda: admission_time or trial.clock(), trial.sessions.max_devices))
        recovery = DeviceRecovery(trial.sessions, queue)
        ticket = trial.store.create(Buyer(ACCOUNT), "d30", "local-test-intent-only", 0)
        trial.begin(ticket)
        require(trial.verify() == "confirmed", "synthetic subscription activation failed")
        paid = trial.store.ledger.account_state(ACCOUNT)

        keyfile = root / "device-keys.db"
        keys = TrialGatewayKeys.create(keyfile)
        denied = Event()
        echo_server = EchoServer((HOST, 0), Echo)
        echo = stack.enter_context(serve(echo_server))
        def start_auth(registry):
            resources = stack.enter_context(ExitStack())
            port = resources.enter_context(serve(ThreadingHTTPServer(
                (HOST, 0), auth_handler(registry, access, denied))))
            return resources, port
        auth_resources, auth = start_auth(keys)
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

        def start_gateway():
            return launch("server", {
                "listen": f"{HOST}:{gw}", "tls": {"cert": "cert.pem", "key": "key.pem"},
                "auth": {"type": "http", "http": {"url": f"http://{HOST}:{auth}/check"}},
                "trafficStats": {"listen": f"{HOST}:{api}", "secret": secret},
                "acl": {"inline": [f"direct(127.0.0.1, tcp/{echo})", "reject(all)"]},
            })
        gateway = start_gateway()

        def stats(path, body=None):
            h = HTTPConnection(HOST, api, timeout=2)
            try:
                h.request("GET" if body is None else "POST", path,
                          body=None if body is None else json.dumps(body),
                          headers={"Authorization": secret, "Content-Type": "application/json"})
                result = h.getresponse()
                require(200 <= result.status < 300, "gateway statistics request failed")
                data = result.read()
                return json.loads(data) if body is None else None
            finally:
                h.close()

        until(lambda: isinstance(stats("/online"), dict), "local gateway failed to start")

        def client(token):
            p = private_port()
            proc = launch("client", {"server": f"{HOST}:{gw}", "auth": token,
                "tls": {"ca": "cert.pem"}, "fastOpen": False,
                "tcpForwarding": [{"listen": f"{HOST}:{p}", "remote": f"{HOST}:{echo}"}]})
            return proc, p

        def assert_denied(rejected_token):
            denied.clear()
            rejected, rejected_port = client(rejected_token)
            require(denied.wait(5), "fresh credential was not rejected by the auth handler")
            require(rejected.wait(5) != 0, "fresh denied client should exit on authentication failure")
            try:
                with socket.create_connection((HOST, rejected_port), timeout=1):
                    raise RuntimeError("fresh denied client exposed a usable forwarder")
            except ConnectionRefusedError:
                pass

        def connect_token(token):
            proc, port = client(token)
            stream = until(lambda: socket.create_connection((HOST, port), timeout=2),
                           "client did not start its loopback forwarder")
            stack.callback(stream.close)
            probe(stream)
            return proc, stream

        def device(handle, registry):
            binding = registry.bind_for_trial(ACCOUNT, handle)
            token = keys.issue(binding.peer_id, int(paid.expires_at.timestamp()), int(time.time()))
            proc, stream = connect_token(token)
            return binding, token, proc, stream

        # Only the synthetic login clock is offset. The gateway key, TLS,
        # transport and the other installation continue using the real clock.
        issuer = trial.sessions
        if expired_login:
            earlier = trial.clock() - timedelta(minutes=16)
            issuer = DeviceSessions(trial.sessions.ledger, lambda: earlier, 1)
        lost_handle, _ = issuer.issue(ACCOUNT)
        lost, token, old_process, old_stream = device(lost_handle, TrialPeerRevocations(issuer))
        if server_first:
            old_source = echo_server.source_after_echo()
            transfer(old_source, old_stream)
        kept_handle, _ = trial.sessions.issue(ACCOUNT)
        kept, kept_token, kept_proc, kept_stream = device(kept_handle, queue)
        if server_first:
            kept_source = echo_server.source_after_echo()
            require(kept_source is not old_source, "control shares the old destination")
            transfer(kept_source, kept_stream)
        live = stats("/online")
        require(live.get(lost.peer_id) == 1 and live.get(kept.peer_id) == 1,
                "expected two distinct authenticated gateway sessions")
        if expired_login:
            def check_only_kept_login():
                with trial.sessions.ledger.transaction() as db:
                    require(db.execute("SELECT handle FROM sessions_v1").fetchall() == [(kept_handle,)],
                            "expected only the other login after expiry cleanup")

            check_only_kept_login()
            probe(old_stream)
            require(queue.revoke_for_verified_account(ACCOUNT, lost_handle) == "pending",
                    "loss report was not queued")
            check_only_kept_login()
        else:
            new_handle, _ = recovery.redeem(recovery.issue_for_verified_account(ACCOUNT, lost_handle))

        # Hold the worker back. The node still recognizes its key and the
        # existing stream is live, but a separate login must already fail.
        require(queue.pending() == [lost] and keys.admit(token, int(time.time())) == lost.peer_id,
                "expected pending revocation and an unchanged node key")
        assert_denied(token)
        # A fresh login with the other key rules out a blanket auth outage.
        control_proc, control_stream = connect_token(kept_token)
        control_stream.close()
        stop(control_proc)
        probe(old_stream)
        probe(kept_stream)

        def tcp_open(peer):
            # /online counts client instances, not TCP streams.
            snapshots = stats("/dump/streams")["streams"] or []
            return any(row["auth"] == peer and row["state"] == "estab"
                       for row in snapshots)

        measurement = {"denied_before_worker": True, "other_login_before_worker": True}
        kicked_at = None
        baseline = None
        if idle_seconds is not None:
            until(lambda: tcp_open(lost.peer_id) and tcp_open(kept.peer_id),
                  "gateway did not observe both TCP streams before revocation")
            require(not select([old_stream], [], [], 0)[0], "old stream was not initially idle")
            baseline = echo_server.bytes_seen()

        def disable(peer):
            nonlocal kicked_at
            require(peer == lost.peer_id, "unexpected revocation target")
            keys.revoke(peer)
            stats("/kick", [peer])
            # Use server acknowledgement as t=0; client and stream are untouched.
            kicked_at = time.monotonic()

        def observe(peer):
            if idle_seconds is not None:
                while True:
                    require(old_process.poll() is None, "old client exited during idle observation")
                    client_listed = peer in stats("/online")
                    stream_listed = tcp_open(peer)
                    readable = bool(select([old_stream], [], [], 0)[0])
                    elapsed = round((time.monotonic() - kicked_at) * 1000)
                    for label, observed in (("online_absent_ms", not client_listed),
                                            ("tcp_absent_ms", not stream_listed),
                                            ("old_socket_readable_ms", readable)):
                        if observed:
                            measurement.setdefault(label, elapsed)
                    remaining = idle_seconds - (time.monotonic() - kicked_at)
                    if remaining <= 0:
                        break
                    time.sleep(min(0.10, remaining))
                for label in ("online_absent_ms", "tcp_absent_ms", "old_socket_readable_ms"):
                    measurement.setdefault(label, None)
                measurement["client_listed_at_last_sample"] = client_listed
                measurement["tcp_listed_at_last_sample"] = stream_listed
                measurement["old_socket_readable_at_last_sample"] = readable
                require(echo_server.bytes_seen() == baseline, "fixture carried data during idle window")
                measurement["idle_observed_ms"] = round((time.monotonic() - kicked_at) * 1000)

            # Never write from the revoked client during the server-first
            # trial. A timeout is inconclusive and cannot confirm the job.
            first_attempt_at = time.monotonic()
            sent = check_revoked_stream(old_source if server_first else old_stream, old_stream)
            if idle_seconds is not None:
                after_write = time.monotonic()
                measurement["server_first"] = server_first
                measurement["first_write_accepted_locally"] = sent
                measurement["first_write_started_ms"] = round((first_attempt_at - kicked_at) * 1000)
                measurement["first_write_closed_ms"] = round((after_write - first_attempt_at) * 1000)
            until(lambda: peer not in stats("/online"), "old gateway session still online")
            if idle_seconds is not None:
                until(lambda: not tcp_open(peer), "revoked TCP stream remains established")
                time.sleep(0.25)
                measurement["destination_observed_until_ms"] = round((time.monotonic() - kicked_at) * 1000)
                require(echo_server.bytes_seen() == baseline,
                        "first post-revocation payload reached the destination")
                require(old_process.poll() is None, "old client exited before post-revocation verification")
                # The destination counter is sampled before this live control write.
                if server_first:
                    transfer(kept_source, kept_stream)
                    measurement["server_control_delivered"] = True
                probe(kept_stream)
                require(tcp_open(kept.peer_id), "control TCP stream closed")
                measurement["old_client_alive"] = True
                measurement["control_delivered"] = True
                metric = "server_payload_delivered" if server_first else "old_payload_delivered"
                measurement[metric] = False if sent else None
            return PeerObservation(peer, not keys.revoked(peer), 0)

        if retry_cleanup:
            # The gateway has acted, but completion cannot commit. SQLite
            # must leave the same work pending and the old key must stay dead.
            ledger = trial.sessions.ledger
            with ledger.transaction() as db:
                db.execute("""CREATE TRIGGER skip_cleanup BEFORE DELETE ON trial_peer_attempts
                              BEGIN SELECT RAISE(IGNORE); END""")
            try:
                queue.process_next(disable, observe)
            except sqlite3.IntegrityError:
                pass
            else:
                raise RuntimeError("skipped cleanup did not abort confirmation")
            with ledger.transaction() as db:
                db.execute("DROP TRIGGER skip_cleanup")
                require(db.execute("SELECT peer,leased FROM trial_peer_attempts").fetchall()
                        == [(lost.peer_id, 1)], "original claim not retained")
            require(queue.pending() == [lost] and keys.revoked(lost.peer_id)
                    and lost.peer_id not in stats("/online"), "revocation did not survive rollback")
            probe(kept_stream)

            # Advance only the replacement worker's synthetic clock past
            # its lease. Do not fast-forward the transport or reuse old evidence.
            worker_time = trial.clock() + timedelta(seconds=31)
            sessions = DeviceSessions(ledger, lambda: worker_time,
                                      trial.sessions.max_devices)
            restarted_worker = TrialPeerRevocations(sessions)

            def read_back(peer):
                require(peer == lost.peer_id and keys.revoked(peer)
                        and peer not in stats("/online") and not tcp_open(peer),
                        "gateway did not confirm the same revoked installation")
                return PeerObservation(peer, False, 0)

            def clock_corrected(peer):
                nonlocal worker_time
                observation = read_back(peer)
                worker_time -= timedelta(seconds=3)
                return observation

            def premature(_):
                raise RuntimeError("gateway contacted during retry delay")

            # Even a complete observation cannot close the second attempt
            # when the worker's UTC has moved behind its own claim.
            require(restarted_worker.process_next(disable, clock_corrected) == "pending"
                    and restarted_worker.pending() == [lost], "accepted a backdated observation")
            assert_denied(token)
            probe(kept_stream)
            worker_time += timedelta(seconds=9)
            require(restarted_worker.process_next(premature, premature) == "pending",
                    "lost delayed retry after clock correction")
            worker_time += timedelta(seconds=1)
            require(restarted_worker.process_next(disable, read_back) == "confirmed"
                    and not restarted_worker.pending(),
                    "restarted worker did not confirm revocation")
            measurement["fresh_read_after_clock_correction"] = True
            measurement["confirmed_after_rollback"] = True
        else:
            require(queue.process_next(disable, observe) == "confirmed", "queue not confirmed")
        try:
            require(old_stream.recv(1) == b"", "old stream remained readable")
        except ConnectionResetError:
            pass  # Timeout is NOT an acceptable disconnect.
        stop(old_process)
        assert_denied(token)
        probe(kept_stream)
        if expired_login:
            require(queue.revoke_for_verified_account(ACCOUNT, lost_handle) == "confirmed",
                    "repeat loss report did not recognize the confirmed revocation")
            check_only_kept_login()
            # A separate, later sign-in is independent of the loss report.
            new_handle, _ = trial.sessions.issue(ACCOUNT)
        new, new_token, new_proc, new_stream = device(new_handle, queue)
        live = stats("/online")
        require(lost.peer_id not in live and live.get(kept.peer_id) == 1 and live.get(new.peer_id) == 1,
                "final online identities do not match")
        if expired_login:
            # A separate, short-lived test key expires before the paid term.
            # Keep this client and its original stream alive across expiry.
            short_handle, short_login = trial.sessions.issue(ACCOUNT)
            short = queue.bind_for_trial(ACCOUNT, short_handle)
            deadline = int(time.time()) + 300
            short_token = keys.issue(short.peer_id, deadline, int(time.time()))
            short_proc, short_stream = connect_token(short_token)
            short_source = echo_server.source_after_echo() if server_first else short_stream
            transfer(short_source, short_stream)

            def disable_expired(peer):
                require(peer == short.peer_id and keys.revoked(peer), "unexpected expiry target")
                stats("/kick", [peer])

            def observe_expired(peer):
                online = peer in stats("/online")
                established = tcp_open(peer)
                return PeerObservation(peer, not keys.revoked(peer), int(online or established))

            admission_time = datetime.fromtimestamp(deadline - 1, timezone.utc)
            try:
                require(access.sweep_expired_keys(keys) == 0 and not keys.revoked(short.peer_id),
                        "key retired before its deadline")
                probe(short_stream)
                until(lambda: tcp_open(short.peer_id), "short-lived connection was not established")
                before = echo_server.bytes_seen()
                admission_time += timedelta(seconds=1)
                if not sweep_first:
                    assert_denied(short_token)
                    require(keys.revoked(short.peer_id), "login did not record expiry")
                require(access.sweep_expired_keys(keys) == 1 and access.pending() == [short]
                        and keys.revoked(short.peer_id), "missing expiry job")
                require(tcp_open(short.peer_id), "connection closed before the expiry worker ran")
                status = access.process_next(disable_expired, observe_expired)
                measurement["expiry_pending_after_kick"] = status == "pending"
                if status == "pending":
                    require(access.pending() == [short], "lost expiry retry")

                # The worker does not send application bytes or close either
                # endpoint. Exercise the original stream before any reconnect.
                check_revoked_stream(short_source, short_stream)
                until(lambda: short.peer_id not in stats("/online") and not tcp_open(short.peer_id),
                      "expired session remained at the gateway")
                time.sleep(0.25)
                require(short_proc.poll() is None and echo_server.bytes_seen() == before,
                        "expired client exited or its payload reached the echo service")
                assert_denied(short_token)
                if status == "pending":
                    admission_time += timedelta(seconds=5)
                    status = access.process_next(disable_expired, observe_expired)
                require(status == "confirmed" and access.sweep_expired_keys(keys) == 0
                        and not access.pending(), "expiry was not confirmed exactly once")
                require(trial.sessions.resolve(short_login) == ACCOUNT, "expiry removed cabinet access")
                measurement["expiry_sweep_first"] = sweep_first
                measurement["expired_stream_closed"] = True
            finally:
                admission_time = None
            short_stream.close()
            stop(short_proc)
            probe(kept_stream)
            probe(new_stream)
            measurement["denied_at_key_expiry"] = True
        # No client, HTTP listener, or tunnel session survives this boundary. Only
        # the node-local private database, certificate, and fixture ledger persist.
        kept_stream.close()
        new_stream.close()
        stop(kept_proc)
        stop(new_proc)
        stop(gateway)
        auth_resources.close()
        keys = TrialGatewayKeys(keyfile)
        _, auth = start_auth(keys)
        start_gateway()
        until(lambda: stats("/online") == {}, "cold-start gateway was not empty")
        parked = root / "parked-keys.db"
        keyfile.rename(parked)
        try:
            assert_denied(kept_token)
            require(not keyfile.exists(), "missing key store was silently recreated")
        finally:
            parked.rename(keyfile)
        ledgerfile = Path(trial.sessions.ledger.path)
        saved = ledgerfile.rename(root / "parked-ledger.db")
        try:
            require(keys.admit(kept_token, int(time.time())) == kept.peer_id,
                    "expected an eligible local key before ledger outage")
            assert_denied(kept_token)
            require(not ledgerfile.exists(), "missing ledger was silently recreated")
        finally:
            saved.rename(ledgerfile)
        measurement["denied_during_ledger_outage"] = True
        assert_denied(token)
        if expired_login:
            require(keys.revoked(short.peer_id), "key expiry lost after restart")
            assert_denied(short_token)
            require(int(time.time()) < deadline, "clock correction was not exercised")
            measurement["denied_after_clock_correction"] = True
        connect_token(kept_token)
        connect_token(new_token)
        require(stats("/online") == {kept.peer_id: 1, new.peer_id: 1},
                "cold-start gateway did not preserve the two eligible profiles")
        require(not queue.pending() and trial.store.ledger.account_state(ACCOUNT) == paid,
                "queue or paid term changed unexpectedly")
        return measurement


def idle_duration(text):
    value = int(text)
    if not 0 <= value <= 15:
        raise argparse.ArgumentTypeError("idle window must be 0 to 15 seconds")
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path, help="pinned upstream Linux/amd64 binary")
    parser.add_argument("--idle-seconds", type=idle_duration,
                        help="also measure passive idle revocation over this window before the first write")
    parser.add_argument("--require-isolation", action="store_true",
                        help="fail unless only loopback is visible to an unprivileged user")
    parser.add_argument("--retry-cleanup", action="store_true",
                        help="simulate lost queue completion and repeat after the worker lease")
    parser.add_argument("--expired-login", action="store_true",
                        help="report a lost gateway profile after account login cleanup")
    parser.add_argument("--sweep-first", action="store_true",
                        help="retire the short-lived key without a new login in --expired-login")
    parser.add_argument("--server-first", action="store_true",
                        help="send from the echo service first after the idle window")
    args = parser.parse_args()
    if args.server_first and args.idle_seconds is None:
        parser.error("--server-first requires --idle-seconds")
    if args.sweep_first and not args.expired_login:
        parser.error("--sweep-first requires --expired-login")
    if args.require_isolation:
        require_isolation()
    measured = smoke(args.binary.resolve(strict=True), args.idle_seconds,
                     retry_cleanup=args.retry_cleanup, expired_login=args.expired_login,
                     server_first=args.server_first, sweep_first=args.sweep_first)
    if args.idle_seconds is not None:
        print(json.dumps(measured, sort_keys=True))
    if args.expired_login:
        print("PASS expired login: held stream closed, reconnect denied after cold restart, "
              "other device and later independent login work, paid term unchanged")
    else:
        print("PASS loopback Hysteria 2: old stream closed; fresh login rejected; other and replacement work; cold restart preserved revocation; paid term unchanged")
