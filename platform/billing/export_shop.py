"""Build the portable, zero-network walkthrough from the exact store assets."""
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from demo_cabinet import WEB, load_brand
from gateway_catalog import available, Node, REGIONS
from storefront import CATALOG


def export():
    now = datetime.now(timezone.utc)
    sample = {"plans": {k: [vars(p) for p in v] for k, v in CATALOG.items()},
              "regions": available([Node(key, i, True, now) for i, key in enumerate(REGIONS)], now)}
    html = (WEB / "store.html").read_text()
    html = html.replace('data-mode="trial"', 'data-mode="offline"')
    policy = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
              "img-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'")
    html = html.replace('<title>', f'<meta http-equiv="Content-Security-Policy" content="{policy}"><title>')
    html = html.replace('/brand.webp', 'data:image/webp;base64,' + base64.b64encode(load_brand()).decode())
    html = html.replace('<link rel="stylesheet" href="/store.css">',
                        '<style>' + (WEB / "store.css").read_text() + '</style>')
    for js in ("shop.js", "store.js"):
        payload = (WEB / js).read_text()
        if js == "shop.js":
            payload += "\nwindow.sample=" + json.dumps(sample) + ";"
        html = html.replace(f'<script src="/{js}"></script>', f'<script>{payload}</script>')
    return html


if __name__ == "__main__":
    with Path(sys.argv[1]).open("x", encoding="utf-8") as file:
        file.write(export())
