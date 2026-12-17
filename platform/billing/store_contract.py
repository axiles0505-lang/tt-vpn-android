"""Generate disposable account snapshots for the Flutter parser. No sockets."""
import json
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from store_demo import Trial


def contract(path):
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    demo = Trial(path, lambda: now)
    mini = demo.auth.exchange(demo.launch())
    web = demo.sessions.issue("synthetic-store")[1]

    def request(endpoint, token, body=None):
        data = json.dumps(body).encode() if body else b""
        env = {"REQUEST_METHOD": "POST" if body else "GET", "PATH_INFO": "/v1/me/" + endpoint,
               "wsgi.input": BytesIO(data), "CONTENT_TYPE": "application/json",
               "CONTENT_LENGTH": str(len(data)), "HTTP_AUTHORIZATION": "Bearer " + token}
        result = {}

        def start(status, headers):
            if status != "200 OK":
                raise RuntimeError("Unexpected status")
            result["usage"] = dict(headers).get("Subscription-Userinfo")
        app = demo.status if endpoint == "subscription" else demo.api
        result["body"] = b"".join(app(env, start)).decode()
        return result

    states = [request("subscription", web)["body"]]
    for i, token in enumerate((mini, web)):
        request("checkout", token, {"request": "fixture_checkout_" + str(i),
                                    "code": ("d30", "d90")[i], "revision": i})
        states.append(request("subscription", web)["body"])
        if demo.verify() != "confirmed":
            raise RuntimeError("Missing confirmation")
        states.append(request("subscription", mini)["body"])
    feed = request("feed", web)
    now += timedelta(days=120)
    web = demo.sessions.issue("synthetic-store")[1]
    states.append(request("subscription", web)["body"])
    return {"states": states, "feed": feed}


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        print(json.dumps(contract(Path(root) / "shop.db")))
