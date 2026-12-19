"""Loopback preflight of the documented Nginx edge and the real pilot app."""
import argparse
from contextlib import contextmanager, ExitStack
from http.client import HTTPSConnection
import json
from pathlib import Path
import socket
import ssl
import stat
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from private_pilot import COOKIE, Pilot
from test_private_pilot import SECRET, launch


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def choose_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def cert(root, tag, san):
    key, crt = root / (tag + "-key.pem"), root / (tag + "-cert.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
                    "-subj", "/CN=" + san.split(":", 1)[1], "-addext", "subjectAltName=" + san,
                    "-keyout", str(key), "-out", str(crt)], check=True, capture_output=True)
    return key, crt


@contextmanager
def process(args, stderr=None):
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def call(port, cafile, path, host, method="GET", body=None, headers=None):
    ctx = ssl.create_default_context(cafile=str(cafile))
    h = HTTPSConnection("127.0.0.1", port, timeout=3, context=ctx)
    try:
        extra = {"Host": host, **(headers or {})}
        if body is not None:
            extra.update({"Content-Type": "application/json"})
        h.request(method, path, body=None if body is None else json.dumps(body), headers=extra)
        result = h.getresponse()
        return result.status, result.headers, result.read()
    finally:
        h.close()


def health(proc, send, expected):
    for _ in range(60):
        require(proc.poll() is None, "local test process exited")
        try:
            code, _, _ = send()
        except (ConnectionError, TimeoutError):
            time.sleep(.05)
            continue
        require(code == expected, "edge or upstream returned an unexpected health status")
        return
    raise RuntimeError("local test process not ready")


def check(nginx, managed=False, site_only=False, runtime_dir=None):
    with TemporaryDirectory(prefix="tt-nginx-pilot-") as work, ExitStack() as stack:
        root = Path(work)
        state = root / "state"
        edge_key, edge_cert = cert(root, "edge", "IP:127.0.0.1")
        back_key, back_cert = cert(root, "backend", "DNS:tt-pilot-backend.internal")
        _, wrong_ca = cert(root, "other", "DNS:tt-pilot-backend.internal")
        backend_port, edge_port, bad_port = choose_port(), choose_port(), choose_port()
        require(len({backend_port, edge_port, bad_port}) == 3, "ports collided, retry")
        host = f"127.0.0.1:{edge_port}"
        origin = "https://" + host
        runtime_dir = (runtime_dir or Path(__file__).parent).resolve(strict=True)
        script = runtime_dir / "private_pilot.py"
        base = [sys.executable, "-B", str(script)]
        # Operator path: insecure directories are rejected and create no DB.
        wide = root / "wide"
        wide.mkdir(mode=0o755)
        wide.chmod(0o755)
        bad_inv = subprocess.run([*base, "--state-dir", str(wide), "invite"], capture_output=True)
        require(bad_inv.returncode != 0 and not tuple(wide.iterdir()), "insecure state was accepted")
        state_link = root / "state-link"
        state_link.symlink_to(wide, target_is_directory=True)
        bad_link = subprocess.run([*base, "--state-dir", str(state_link), "invite"], capture_output=True)
        require(bad_link.returncode != 0 and not tuple(wide.iterdir()), "symlink state directory was accepted")

        boot = subprocess.run([*base, "--state-dir", str(state), "pending"], check=True, capture_output=True)
        require(not boot.stdout, "new private database was not empty")
        db = state / "private-pilot.sqlite"
        require(stat.S_IMODE(state.stat().st_mode) == 0o700 and stat.S_IMODE(db.stat().st_mode) == 0o600,
                "database or state directory is not owner-only")
        pilot = Pilot(db)
        owner, code = pilot.invite(2, None if site_only else 112233)
        _, denied_code = pilot.invite()
        output = stack.enter_context((root / "backend-errors.log").open("w"))
        back_key.chmod(0o600)
        launch_origin = [sys.executable, "-B", str(script.with_name("pilot_wsgi.py")), "--state-dir", str(state)] \
            if managed else [*base, "--state-dir", str(state), "serve"]
        start_args = [*launch_origin, "--origin", origin, "--port", str(backend_port),
                      "--cert", str(back_cert), "--key", str(back_key)]
        if not site_only:
            fixture_token = root / "fixture-bot"
            fixture_token.write_bytes(SECRET)
            fixture_token.chmod(0o600)
            start_args.extend(["--bot-token-file", str(fixture_token)])
        else:
            unit = script.with_name("tt-vpn-private-pilot.service").read_text()
            starts = [line for line in unit.splitlines() if line.startswith("ExecStart=")]
            require(len(starts) == 1 and "pilot_wsgi.py" in starts[0]
                    and "--bot-token-file" not in starts[0],
                    "example unit no longer starts the site without a bot file")

        def verify_upstream(upstream):
            # Real TLS with expected DNS SAN via SNI, without changing DNS.
            for _ in range(60):
                require(upstream.poll() is None, "private pilot exited")
                try:
                    with socket.create_connection(("127.0.0.1", backend_port), .5) as raw:
                        with ssl.create_default_context(cafile=str(back_cert)).wrap_socket(
                                raw, server_hostname="tt-pilot-backend.internal"):
                            return
                except (ConnectionRefusedError, TimeoutError):
                    time.sleep(.05)
            raise RuntimeError("failed to establish verified upstream TLS")

        if managed:
            # With an unsafe state file the process must fail before listening.
            symlink_state = root / "symlink-db"; symlink_state.mkdir(mode=0o700)
            new_target = root / "unsafe.sqlite"
            (symlink_state / "private-pilot.sqlite").symlink_to(new_target)
            bad = start_args.copy()
            bad[bad.index("--state-dir")+1] = str(symlink_state)
            bad_db = subprocess.run(bad, timeout=5, capture_output=True)
            require(bad_db.returncode != 0 and not new_target.exists(), "managed backend allowed a symlink database")

        def start_upstream():
            upstream = stack.enter_context(process(start_args, stderr=output))
            verify_upstream(upstream)
            return upstream

        def stop_upstream(upstream):
            upstream.terminate()  # SIGTERM from the supervisor, never SIGKILL.
            require(upstream.wait(12) == 0, "graceful Gunicorn shutdown failed")

        upstream = start_upstream()

        source = (runtime_dir / "pilot_nginx.conf").read_text()
        def render(listen_port, upstream_ca):
            rendered = source.replace("listen 443 ssl;", f"listen 127.0.0.1:{listen_port} ssl;")
            rendered = rendered.replace("server_name pilot.example.invalid;", "server_name 127.0.0.1;")
            for old, new in [('"pilot.example.invalid"', '"' + host + '"'),
                    ("/etc/tt-pilot/edge-fullchain.pem",str(edge_cert)),
                    ("/etc/tt-pilot/edge-key.pem",str(edge_key)),
                    ("/etc/tt-pilot/backend-ca.pem",str(upstream_ca)),
                    ("127.0.0.1:8443",f"127.0.0.1:{backend_port}")]:
                rendered = rendered.replace(old,new)
            return rendered

        def start_edge(listen_port, upstream_ca, name):
            prefix = root / name
            prefix.mkdir()
            for item in ("client", "proxy", "fastcgi", "uwsgi", "scgi"):
                (prefix / item).mkdir()
            conf = prefix / "nginx.conf"
            conf.write_text("worker_processes 1; daemon off; master_process off; error_log stderr crit; "
                            "pid nginx.pid; events { worker_connections 128; } http { "
                            "client_body_temp_path client; proxy_temp_path proxy; fastcgi_temp_path fastcgi; "
                            "uwsgi_temp_path uwsgi; scgi_temp_path scgi; " +
                            render(listen_port, upstream_ca) + " }")
            args = [nginx, "-p", str(prefix) + "/", "-c", str(conf)]
            syntax = subprocess.run([*args, "-t"], capture_output=True, text=True)
            require(syntax.returncode == 0, "Nginx rejected the sample configuration: " + syntax.stderr)
            return stack.enter_context(process(args))

        edge = start_edge(edge_port, back_cert, "edge")
        bad = start_edge(bad_port, wrong_ca, "invalid-ca")
        send = lambda path, **kwargs: call(edge_port, edge_cert, path, kwargs.pop("host",host), **kwargs)
        health(edge, lambda: send("/pilot/"), 200)
        health(bad, lambda: call(bad_port, edge_cert, "/pilot/", host), 502)

        for path in ("/pilot/", "/pilot/mini", "/pilot/pilot.js", "/pilot/pilot.css"):
            status, h, body = send(path)
            require(status == 200 and h.get("Cache-Control") == "no-store" and body, "pilot asset not served")
        for path in ("/sample/session", "/v1/me/checkout", "/v1/me/feed", "/pilot/api/web/checkout", "/pilot/admin", "/"):
            require(send(path)[0] == 404, "an unlisted path escaped the edge allowlist")
        require(send("/pilot/", host="other.invalid")[0] == 421, "foreign Host was not rejected")
        forged = {"Origin":"https://other.invalid", "Forwarded":"proto=https;host=" + host,
                  "X-Forwarded-Host":host, "X-Forwarded-Proto":"https"}
        enter = "/pilot/api/web/enter"
        require(send(enter, method="POST", body={"invite":denied_code}, headers=forged)[0] == 403,
                "foreign Origin or forwarded headers were accepted")
        require(send(enter, method="POST", body={"invite":code})[0] == 403, "missing Origin was accepted")
        browser = {"Origin":origin}
        status, hdr, _ = send(enter, method="POST", body={"invite":code}, headers=browser)
        require(status == 200, "valid invitation failed through edge")
        raw_cookie = hdr.get("Set-Cookie", "")
        require(raw_cookie.startswith(COOKIE + "=") and all(f in raw_cookie for f in ("Secure", "HttpOnly", "SameSite=Strict")),
                "protected browser cookie not returned")
        browser["Cookie"] = raw_cookie.split(";",1)[0]
        require(send("/pilot/api/web/request", method="POST", body={}, headers=browser)[0] == 200,
                "same-origin web request was rejected")
        require(send("/pilot/api/web/cancel", method="POST", body={}, headers={**browser,"Origin":"http://" + host})[0] == 403,
                "foreign Origin could change an authenticated session")
        signed_launch=launch(112233,int(time.time()),"edge-test")
        status, mini_headers, proof = send("/pilot/api/mini/enter", method="POST",
                                 body={"initData":signed_launch}, headers=browser)
        if site_only:
            require(status == 503 and mini_headers.get("Set-Cookie") is None
                    and json.loads(proof) == {"error": "unavailable"},
                    "Mini App should not issue a session without a configured bot")
            status, _, info = send("/pilot/api/web/status", headers=browser)
            require(status == 200 and json.loads(info)["requested"] is True,
                    "site-only invitation or saved request stopped working")
            # Rehearse the operator's logical archive CLI, never restore live SQLite.
            original_ticket = pilot.pending_requests()[0][0]
            pilot.decide(original_ticket, "approved")
            archive_cli = [sys.executable, "-B", str(Path(__file__).with_name("pilot_intake_archive.py"))]
            archive = root / "synthetic-intake.json"
            checksum = subprocess.run([*archive_cli, "save", str(state), str(archive)],
                                      check=True, capture_output=True, text=True, timeout=10).stdout.strip()
            pilot.revoke(owner)  # Simulate a revocation *after* taking the snapshot.
            stop_upstream(upstream)
            restored = root / "restored-state"
            subprocess.run([*archive_cli, "restore-quarantined", str(archive), checksum, str(restored)],
                           check=True, capture_output=True, timeout=10)
            start_args[start_args.index("--state-dir") + 1] = str(restored)
            start_upstream()
            require(send("/pilot/")[0] == 200, "restored cabinet did not open")
            require(send("/pilot/api/web/status", headers=browser)[0] == 403,
                    "restored cabinet accepted an old browser session")
            require(send(enter, method="POST", body={"invite":denied_code}, headers={"Origin":origin})[0] == 403,
                    "restored cabinet accepted an old unused invitation")
            recovered = Pilot(restored / "private-pilot.sqlite")
            require(not recovered.pending_requests(), "historical request entered the live queue")
            fresh_member, new_invite = recovered.invite()
            status, new_headers, _ = send(enter, method="POST", body={"invite":new_invite}, headers={"Origin":origin})
            require(status == 200 and new_headers.get("Set-Cookie"), "fresh invitation failed after recovery")
            fresh_browser = {"Cookie":new_headers["Set-Cookie"].split(";",1)[0], "Origin":origin}
            status, _, info = send("/pilot/api/web/status", headers=fresh_browser)
            require(status == 200 and json.loads(info)["requested"] is False
                    and json.loads(info)["review"] is None, "fresh participant inherited a historic request")
            status, _, info = send("/pilot/api/web/request", method="POST", body={}, headers=fresh_browser)
            require(status == 200 and json.loads(info)["review"] == "pending", "new request was not pending")
            queue = recovered.pending_requests()
            require(len(queue) == 1 and queue[0][1] == fresh_member and queue[0][0] != original_ticket,
                    "fresh request did not get independent operator review")
            records = json.loads((restored / "history-only.json").read_bytes())["historical_requests"]
            require(len(records) == 1 and records[0][0] == original_ticket and records[0][2] == "approved",
                    "operator history did not retain the old approved request")
            print("PASS quarantine recovery via HTTPS: prior approval historical only; old access denied;")
            print("new independent invitation opened an empty cabinet and created a distinct pending request")
            print("PASS site-only HTTPS: invitation without Telegram, protected session and request status;")
            print("Mini App did not issue a session; no bot-token file supplied")
            return
        require(status == 200, "a signed invited Mini App launch failed through the edge")
        mini = {"Authorization":"Bearer " + json.loads(proof)["token"]}
        status, _, info = send("/pilot/api/mini/status",headers=mini)
        require(status == 200 and json.loads(info)["requested"], "Mini App did not see website request")
        if managed:
            stop_upstream(upstream)
            require(send("/pilot/")[0] == 502, "Nginx did not fail closed during backend downtime")
            upstream = start_upstream()
            require(send("/pilot/")[0] == 200, "edge did not recover after backend restart")
            for ch,headers in (("web",browser),("mini",mini)):
                status,_,data=send(f"/pilot/api/{ch}/status",headers=headers)
                require(status==200 and json.loads(data)["requested"], "session or request did not survive restart")
            require(send(enter,method="POST",body={"invite":code},headers={"Origin":origin})[0]==403,
                    "restart resurrected a consumed invite")
            require(send("/pilot/api/mini/enter", method="POST",
                         body={"initData":signed_launch}, headers={"Origin":origin})[0]==403,
                    "restart accepted a replayed signed launch")
            pilot.revoke(owner)
            stop_upstream(upstream)
            upstream = start_upstream()
            for ch,headers in (("web",browser),("mini",mini)):
                require(send(f"/pilot/api/{ch}/status",headers=headers)[0]==403, "revoked session survived restart")
            require(not pilot.pending(), "revoked request returned after restart")
            print("PASS Gunicorn restart: graceful SIGTERM, edge 502 during downtime, same TLS and private state,")
            print("live Web/Mini App sessions and request persisted; spent invitation, replay and revocation stayed denied")
        # A burst of malformed invitations may never bypass rate limiting or consume a valid invitation.
        probes = [send(enter, method="POST", body={"invite":"not valid"},headers={"Origin":origin})[0] for _ in range(10)]
        require(all(code in (403,429) for code in probes) and 429 in probes, "entry rate limit was not enforced")
        print("PASS Nginx preflight: verified edge and upstream TLS, wrong CA rejected, exact Host/Origin, allowlist,")
        print("secure Web/Mini App sessions and shared request, owner-only state, and entry throttling")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", default="nginx")
    parser.add_argument("--managed", action="store_true")
    parser.add_argument("--site-only", action="store_true", help="test the default managed site without a bot")
    parser.add_argument("--runtime-dir", type=Path, help="test the unpacked site runtime with checkout-only operator fixtures")
    args = parser.parse_args()
    if args.runtime_dir and not args.site_only:
        parser.error("--runtime-dir is only used for the site-only preflight")
    check(args.nginx, args.managed or args.site_only, site_only=args.site_only, runtime_dir=args.runtime_dir)
