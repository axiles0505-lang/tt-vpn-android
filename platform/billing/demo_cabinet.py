"""Local-only independent web cabinet preview. No real accounts or money."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import base64
import re
import hmac
import secrets
from wsgiref.simple_server import make_server
from renewal import RenewalLedger, Order, Plan, VerifiedPayment
from subscription_api import make_subscription_api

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


def make_demo_cabinet(token, now=None):
    now = now or datetime.now(timezone.utc)
    brand = load_brand()
    ledger = RenewalLedger()
    ledger.add_order(Order("demo-order", "demo-account", Plan("demo", 30, 19900)))
    ledger.apply_verified_payment(
        VerifiedPayment("demo-payment", "demo-order", 19900, "RUB", True),
        now - timedelta(days=31))
    def resolve(candidate):
        if not candidate.isascii():
            return None
        return "demo-account" if hmac.compare_digest(token, candidate) else None
    api = make_subscription_api(ledger, resolve, lambda: now)

    def app(environ, start_response):
        if environ.get("PATH_INFO") == "/v1/me/subscription":
            return api(environ, start_response)
        asset = ASSETS.get(environ.get("PATH_INFO"))
        if asset is None:
            status, data, mime = "404 Not Found", b"Not found", "text/plain"
        elif environ.get("REQUEST_METHOD") != "GET":
            status, data, mime = "405 Method Not Allowed", b"Method not allowed", "text/plain"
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


if __name__ == "__main__":
    token = secrets.token_urlsafe(32)
    print("Local synthetic demo: http://127.0.0.1:8080")
    print("Temporary demo token:", token, flush=True)
    with make_server("127.0.0.1", 8080, make_demo_cabinet(token)) as server:
        server.serve_forever()
