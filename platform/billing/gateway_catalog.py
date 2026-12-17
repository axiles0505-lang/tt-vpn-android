"""Synthetic inventory. Never include a live endpoint or subscriber secret."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote

from sqlite_ledger import utc


@dataclass(frozen=True)
class Node:
    region: str
    load: int
    online: bool
    checked_at: datetime


REGIONS = {"ams": ("Нидерланды", "Амстердам"), "fra": ("Германия", "Франкфурт")}


def available(nodes, now):
    # A missing probe or overfull server is not a safe default.
    ready = {}
    for node in nodes:
        if (node.online is True and node.region in REGIONS
                and isinstance(node.checked_at, datetime) and node.checked_at.utcoffset() is not None
                and type(node.load) is int and 0 <= node.load < 85
                and timedelta(0) <= utc(now) - utc(node.checked_at) < timedelta(minutes=2)):
            ready[node.region] = min(ready.get(node.region, 100), node.load)
    return [{"id": k, "country": REGIONS[k][0], "city": REGIONS[k][1]}
            for k in sorted(ready, key=lambda k: (ready[k], k))]


def synthetic_feed(store, buyer, inventory):
    now = utc(store.clock())
    nodes = available(inventory, now)
    if not nodes:
        raise RuntimeError("Do not replace an existing library with an empty list")
    state = store.summary(buyer)
    if state["state"] != "active":
        raise PermissionError("Subscription unavailable")
    lines = [f"hy2://synthetic@{n['id']}.invalid:443#{quote(n['country'])}" for n in nodes]
    expiry = datetime.fromisoformat(state["expires_at"])
    return "\n".join(lines), f"expire={int(expiry.timestamp())}"
