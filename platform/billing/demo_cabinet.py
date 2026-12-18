"""Local-only independent web cabinet preview. No real accounts or money."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import base64
import json
import re
import hmac
from wsgiref.simple_server import make_server
from renewal import RenewalLedger, Order, Plan, VerifiedPayment
from staging_check import QuietRequest
from subscription_api import make_subscription_api, subscription_snapshot

ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/assets/cabinet.css": ("cabinet.css", "text/css; charset=utf-8"),
    "/assets/cabinet.js": ("cabinet.js", "text/javascript; charset=utf-8"),
    "/assets/tt-brand.webp": (None, "image/webp"),
}
WEB = Path(__file__).resolve().parent / "web"
BRAND = WEB.parents[1] / "client/lib/brand_art.dart"


def load_brand():
    source = BRAND.read_text(encoding="utf-8")
    match = re.search(r"const brandArtworkBase64 = '([A-Za-z0-9+/=]+)';", source)
    if not match:
        raise ValueError("Brand artwork not found")
    data = base64.b64decode(match.group(1), validate=True)
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("Invalid brand artwork")
    return data


def _local_request(env):
    host = "127.0.0.1:" + env.get("SERVER_PORT", "")
    return (env.get("REMOTE_ADDR") == "127.0.0.1" and env.get("HTTP_HOST") == host
            and not env.get("QUERY_STRING")
            and not any(k in ("HTTP_FORWARDED", "HTTP_VIA") or k.startswith("HTTP_X_FORWARDED_")
                        or k == "HTTP_X_REAL_IP" for k in env)
            and env.get("HTTP_ORIGIN", "http://" + host) == "http://" + host
            and env.get("HTTP_SEC_FETCH_SITE") in (None, "none", "same-origin"))


def make_demo_cabinet(token=None, now=None):
    now = now or datetime.now(timezone.utc)
    brand = load_brand()
    ledger = RenewalLedger()
    ledger.add_order(Order("demo-order", "demo-account", Plan("demo", 30, 19900)))
    ledger.apply_verified_payment(
        VerifiedPayment("demo-payment", "demo-order", 19900, "RUB", True),
        now - timedelta(days=31))
    def resolve(candidate):
        if not token or not candidate.isascii():
            return None
        return "demo-account" if hmac.compare_digest(token, candidate) else None
    api = make_subscription_api(ledger, resolve, lambda: now)

    def app(environ, start_response):
        path = environ.get("PATH_INFO")
        asset = ASSETS.get(path)
        if not _local_request(environ):
            status, data, mime = "403 Forbidden", b"Local only", "text/plain"
        elif path == "/v1/me/subscription":
            return api(environ, start_response)
        elif environ.get("REQUEST_METHOD") != "GET":
            status, data, mime = "405 Method Not Allowed", b"Method not allowed", "text/plain"
        elif path == "/sample/subscription" and token is None:
            # The standalone preview has no bearer session or account selector.
            if environ.get("HTTP_X_TT_DEMO") != "read-only" or "HTTP_AUTHORIZATION" in environ:
                status, data, mime = "403 Forbidden", b"Sample only", "text/plain"
            else:
                sample = subscription_snapshot(ledger.account_state("demo-account"), now)
                status, data, mime = "200 OK", json.dumps(sample).encode(), "application/json"
        elif asset is None:
            status, data, mime = "404 Not Found", b"Not found", "text/plain"
        else:
            filename, mime = asset
            status, data = "200 OK", brand if filename is None else (WEB / filename).read_bytes()
        start_response(status, [
            ("Content-Type", mime), ("Content-Length", str(len(data))),
            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
        ])
        return [data]
    return app


def serve_demo():
    with make_server("127.0.0.1", 8080, make_demo_cabinet(), handler_class=QuietRequest) as server:
        print("http://127.0.0.1:8080", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    serve_demo()
