"""Read-only, offline comparison of two complete synthetic storefront event streams."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys

from mini_auth import unique_object
from staging_restore import _check_state
from storefront import receipt_id

CURRENCIES = {"web": "RUB", "mini": "XTR"}
MAX_BYTES = 4 * 1024 * 1024


def expected_rows(document):
    if (not isinstance(document, dict) or set(document) != {"format", "complete_channels", "events"}
            or document["format"] != "tt-vpn-synthetic-statement-v1"
            or document["complete_channels"] != ["web", "mini"]
            or not isinstance(document["events"], list)):
        raise ValueError("Both complete synthetic channels are required")
    result = {}
    for number, row in enumerate(document["events"], 1):
        if not isinstance(row, dict) or set(row) != {
            "channel", "kind", "charge_id", "order", "amount_minor", "currency"
        }:
            raise ValueError("Invalid statement columns")
        channel, kind = row["channel"], row["kind"]
        if (channel not in ("web", "mini") or kind not in ("charge", "refund")
                or row["currency"] != CURRENCIES[channel]
                or type(row["amount_minor"]) is not int or row["amount_minor"] <= 0
                or not isinstance(row["order"], str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{32}", row["order"])):
            raise ValueError("Invalid statement event")
        key = (receipt_id(channel, row["charge_id"]), kind)
        if key in result:
            raise ValueError("Ambiguous duplicate statement event")
        result[key] = (number, (row["order"], row["amount_minor"], row["currency"]))
    return result


def compare(snapshot, statement):
    expected = expected_rows(statement)
    actual, holds = {}, 0
    # Never instantiate a writable Store or a ledger that creates tables.
    uri = Path(snapshot).resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"checkouts_v1", "checkout_review"} <= tables:
            raise ValueError("Not a storefront snapshot")
        _check_state(db, tables)
        for charge, order, amount, currency in db.execute("""
            SELECT p.id,p.order_id,p.amount,p.currency FROM payments p
            JOIN checkouts_v1 c ON c.id=p.order_id
        """):
            actual[charge, "charge"] = (order, amount, currency)
        for charge, kind, order, amount, currency in db.execute("""
            SELECT r.charge,r.kind,r.order_id,o.amount,o.currency
            FROM checkout_review r JOIN orders o ON o.id=r.order_id
        """):
            holds += 1
            actual[charge, kind] = (order, amount, currency)
    # No account, external charge/order identifier, receipt or secret leaves the report.
    report = {"channels": {c: {"matched": 0, "missing_local": 0, "local_only": 0,
                               "different": 0} for c in CURRENCIES},
              "statement_rows_to_check": [], "manual_review_records": holds}
    for key in sorted(expected.keys() | actual.keys()):
        channel = key[0].partition(":")[0]
        if key not in expected:
            category = "local_only"
        elif key not in actual:
            category = "missing_local"
        elif expected[key][1] != actual[key]:
            category = "different"
        else:
            category = "matched"
        report["channels"][channel][category] += 1
        if key in expected and category != "matched":
            report["statement_rows_to_check"].append(expected[key][0])
    report["statement_rows_to_check"].sort()
    report["consistent"] = not any(
        stats[k] for stats in report["channels"].values()
        for k in ("missing_local", "local_only", "different"))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--statement", type=Path, required=True)
    args = parser.parse_args()
    try:
        with args.statement.open("rb") as file:
            body = file.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("Statement too large")
        report = compare(args.snapshot, json.loads(body.decode("utf-8"), object_pairs_hook=unique_object))
    except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError, OverflowError):
        print("Invalid or unavailable synthetic statement or storefront snapshot", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0 if report["consistent"] else 1


if __name__ == "__main__":
    sys.exit(main())
