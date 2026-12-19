"""Private development WSGI contract; no real authentication or public deployment.

The caller supplies an authenticated session resolver. No routes accept payment
confirmations, account IDs, or VPN keys from the client.
"""
import json
import sqlite3
from datetime import datetime, timezone


def make_subscription_api(ledger, resolve_session, clock=None):
    clock = clock or (lambda: datetime.now(timezone.utc))

    def app(environ, start_response):
        def reply(status, payload, extra=()):
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            start_response(status, [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(data))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                *extra,
            ])
            return [data]

        if environ.get("PATH_INFO") != "/v1/me/subscription":
            return reply("404 Not Found", {"error": "not_found"})
        if environ.get("REQUEST_METHOD") != "GET":
            return reply("405 Method Not Allowed", {"error": "method_not_allowed"},
                         [("Allow", "GET")])
        auth = environ.get("HTTP_AUTHORIZATION", "")
        if not auth.startswith("Bearer ") or not 1 <= len(auth[7:]) <= 4096:
            return reply("401 Unauthorized", {"error": "unauthorized"},
                         [("WWW-Authenticate", "Bearer")])
        try:
            account_id = resolve_session(auth[7:])
            if account_id:
                now = clock()
                current = ledger.account_state(account_id)
        except (sqlite3.Error, OSError):
            return reply("503 Service Unavailable", {"error": "unavailable"})
        if not account_id:
            return reply("401 Unauthorized", {"error": "unauthorized"},
                         [("WWW-Authenticate", "Bearer")])
        return reply("200 OK", subscription_snapshot(current, now))

    return app


def subscription_snapshot(current, now):
    if current is None:
        state, expires_at = "none", None
    else:
        expires_at = current.expires_at.astimezone(timezone.utc).isoformat()
        if now >= current.expires_at:
            state = "expired"
        elif current.provisioning_pending:
            state = "pending_activation"
        else:
            state = "active"
    return {
        "schema_version": 1,
        "state": state,
        "expires_at": expires_at,
        "server_time": now.astimezone(timezone.utc).isoformat(),
        "can_renew": True,
    }
