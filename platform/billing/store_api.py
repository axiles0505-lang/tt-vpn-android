"""Authenticated private API. Caller supplies a trusted, channel-aware checkout factory.
No HTTP path for accepting payments, binding accounts or marking access active.
"""
import json
import sqlite3

from feed_pairing import FeedPairing
from gateway_catalog import available, synthetic_feed
from mini_auth import unique_object


def respond(start, status, data, mime="application/json; charset=utf-8", extra=()):
    if not isinstance(data, bytes):
        data = json.dumps(data, ensure_ascii=False).encode()
    start(status, [("Content-Type", mime), ("Content-Length", str(len(data))),
                   ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                   ("Referrer-Policy", "no-referrer"), *extra])
    return [data]


def body(env, keys):
    if env.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
        raise ValueError("JSON required")
    n = int(env.get("CONTENT_LENGTH", "0"))
    if not 0 < n <= 12288:
        raise ValueError("Invalid size")
    raw = env["wsgi.input"].read(n)
    if len(raw) != n:
        raise ValueError("Truncated body")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    if not isinstance(data, dict) or set(data) != keys:
        raise ValueError("Wrong fields")
    return data


def make_store_api(store, auth, inventory, begin):
    pairing = FeedPairing(auth.sessions)
    routes = {"/v1/mini/session": "POST", "/v1/me/store": "GET",
              "/v1/me/pair": "POST", "/v1/device/exchange": "POST",
              "/v1/me/feed": "GET", "/v1/me/checkout": "POST"}

    def app(env, start):
        path = env["PATH_INFO"]
        if path not in routes or env.get("QUERY_STRING"):
            return respond(start, "404 Not Found", {"error": "unknown"})
        if env["REQUEST_METHOD"] != routes[path]:
            return respond(start, "405 Method Not Allowed", {"error": "method"},
                           extra=[("Allow", routes[path])])
        try:
            if path == "/v1/mini/session":
                token = auth.exchange(body(env, {"initData"})["initData"])
                return respond(start, "200 OK", {"token": token})
            if path == "/v1/device/exchange":
                token = pairing.exchange(body(env, {"code"})["code"])
                return respond(start, "200 OK", {"token": token})
            header = env.get("HTTP_AUTHORIZATION", "")
            token = header[7:] if header.startswith("Bearer ") else ""
            resolve = auth.resolve
            buyer = resolve(token)
            if not buyer and path == "/v1/me/feed":
                resolve = pairing.resolve
                buyer = resolve(token)
            if not buyer:
                raise PermissionError()
            if path == "/v1/me/pair":
                body(env, set())
                if store.summary(buyer)["state"] != "active":
                    raise PermissionError()
                if not available(inventory(), store.clock()):
                    # Preserve any existing grant while no list can be issued.
                    raise RuntimeError("No demo capacity")
                return respond(start, "200 OK", pairing.issue(token))
            if path == "/v1/me/store":
                state = store.summary(buyer)
                state["regions"] = available(inventory(), store.clock())
                return respond(start, "200 OK", state)
            if path == "/v1/me/feed":
                data, usage = synthetic_feed(store, buyer, inventory())
                # Inventory can block. Recheck the same type of credential
                # after building the list, before sending even the expiry.
                if resolve(token) != buyer:
                    raise PermissionError()
                return respond(start, "200 OK", data.encode(), "text/plain; charset=utf-8",
                               [("Subscription-Userinfo", usage)])
            item = body(env, {"code", "request", "revision"})
            if not available(inventory(), store.clock()):
                raise RuntimeError("No demo capacity")
            ticket = store.create(buyer, **item)
            result = {"id": ticket.id}
            if not ticket.paid:
                # The provider adapter must create/recover the same invoice by ticket.id.
                link = begin(ticket)
                if link is not None:
                    result["url"] = link
            return respond(start, "200 OK", result)
        except PermissionError:
            return respond(start, "403 Forbidden", {"error": "access_denied"})
        except (ValueError, RecursionError, TypeError):
            if path in ("/v1/device/exchange", "/v1/me/pair"):
                return respond(start, "400 Bad Request", {"error": "invalid_request"})
            if path == "/v1/mini/session":
                return respond(start, "401 Unauthorized", {"error": "unauthorized"})
            return respond(start, "409 Conflict", {"error": "check_order"})
        except (OSError, RuntimeError, sqlite3.Error):
            return respond(start, "503 Service Unavailable", {"error": "unavailable"})
    return app
