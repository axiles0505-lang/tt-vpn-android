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
    # One .invalid endpoint per trial region. Pick its latest observation
    # before filtering, so an older success cannot hide a new outage.
    now = utc(now)
    latest = {}
    for node in nodes:
        if (not isinstance(node, Node) or not isinstance(node.region, str)
                or node.region not in REGIONS or not isinstance(node.checked_at, datetime)
                or node.checked_at.utcoffset() is None):
            continue
        at = utc(node.checked_at)
        if not timedelta(0) <= now - at < timedelta(minutes=2):
            continue
        load = (node.load if node.online is True and type(node.load) is int
                and 0 <= node.load < 85 else None)
        previous = latest.get(node.region)
        if previous is None or at > previous[0]:
            latest[node.region] = (at, load)
        elif at == previous[0] and load != previous[1]:
            # Conflicting observations with identical timestamps are ambiguous.
            latest[node.region] = (at, None)
    ready = {region: load for region, (_, load) in latest.items() if load is not None}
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
