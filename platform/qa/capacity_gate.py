"""Offline four-node N-1 capacity worksheet. Never opens a network connection."""
import argparse
import csv
import json
import sys
from pathlib import Path

NODES = ("A", "B", "C", "D")
COLUMNS = ("lost_node", "source", "active_clients_min", "window_seconds",
           "down_payload_mbps_min", "up_payload_mbps_min")
TYPES = {"observed_joint_window", "synthetic"}


def integer(value, low=0, high=10**9):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise ValueError("expected a nonnegative whole number")
    if len(value) > 10 or not low <= int(value) <= high:
        raise ValueError("number outside supported range")
    return int(value)


def read_windows(stream):
    reader = csv.DictReader(stream, strict=True)
    if tuple(reader.fieldnames or ()) != COLUMNS:
        raise ValueError("expected the documented CSV header; do not include raw logs")
    windows = {}
    for row in reader:
        node, source = row["lost_node"], row["source"]
        if None in row or node not in NODES or source not in TYPES or node in windows:
            raise ValueError("unexpected, duplicate or ambiguous outage row")
        windows[node] = (source, *(integer(row[key]) for key in COLUMNS[2:]))
    return windows


def evaluate(windows, *, clients=1000, down_per_client=5, up_per_client=5,
             reserve=30, seconds=300, planned_per_node=2500):
    demand = {"down": clients * down_per_client, "up": clients * up_per_client}
    # Round up to whole decimal Mbps without binary floats.
    needed = {k: (v * 100 + 99 - reserve) // (100 - reserve) for k, v in demand.items()}
    plan = 3 * planned_per_node
    result = {
        "scope": "aggregate N-1 payload capacity only; not production approval",
        "production_approved": False, "functional_failover_verified": False,
        "active_clients_required": clients, "minimum_window_seconds": seconds,
        "reserve_percent_assumption": reserve,
        "demand_mbps": demand, "minimum_measured_mbps": needed,
        "model_only": {"four_equal_assumed_payload_limits_mbps_each": planned_per_node,
                       "after_any_single_loss_mbps_each_direction": plan,
                       "meets_arithmetic": plan >= max(needed.values())},
        "outages": {}, "worst_observed_margin_mbps": {}, "verdict": "INCOMPLETE",
    }
    observed = {}
    for node in NODES:
        if node not in windows:
            result["outages"][node] = {"result": "MISSING"}
            continue
        source, active, duration, down, up = windows[node]
        if source != "observed_joint_window":
            result["outages"][node] = {"result": "SYNTHETIC_NOT_EVIDENCE"}
            continue
        margins = {"down": down - needed["down"], "up": up - needed["up"]}
        observed[node] = margins
        reasons = []
        if active < clients:
            reasons.append("too_few_active_clients")
        if duration < seconds:
            reasons.append("window_too_short")
        reasons.extend(k + "_below_floor" for k, v in margins.items() if v < 0)
        result["outages"][node] = {"result": "BELOW_REQUIREMENTS" if reasons else "MET",
                                   "reasons": reasons, "active_clients_min": active,
                                   "window_seconds": duration, "margin_mbps": margins}
    if observed:
        for direction in demand:
            margin = min(v[direction] for v in observed.values())
            result["worst_observed_margin_mbps"][direction] = {
                "margin": margin, "lost_nodes": [n for n, v in observed.items()
                                                  if v[direction] == margin]}
    if any(v["result"] == "BELOW_REQUIREMENTS" for v in result["outages"].values()):
        result["verdict"] = "BELOW_REQUIREMENTS"
    elif len(observed) == len(NODES):
        result["verdict"] = "OBSERVED_AGGREGATE_FLOOR_MET"
    return result


def argument(low, high):
    return lambda v: integer(v, low, high)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csv_file", nargs="?", type=Path, help="sanitized local CSV; omit for plan")
    cli.add_argument("--clients", type=argument(1, 10**6), default=1000)
    cli.add_argument("--down-per-client", type=argument(1, 10**5), default=5)
    cli.add_argument("--up-per-client", type=argument(1, 10**5), default=5)
    cli.add_argument("--reserve", type=argument(0, 99), default=30)
    cli.add_argument("--seconds", type=argument(1, 86400), default=300)
    cli.add_argument("--planned-per-node", type=argument(1, 10**8), default=2500)
    a = cli.parse_args(argv)
    try:
        windows = {}
        if a.csv_file:
            with a.csv_file.open(encoding="utf-8", newline="") as stream:
                windows = read_windows(stream)
        result = evaluate(windows, clients=a.clients, down_per_client=a.down_per_client,
                          up_per_client=a.up_per_client, reserve=a.reserve,
                          seconds=a.seconds, planned_per_node=a.planned_per_node)
    except (OSError, ValueError, csv.Error):
        print("Invalid or unreadable local evidence; see capacity-acceptance.md.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["verdict"] == "OBSERVED_AGGREGATE_FLOOR_MET" else 1


if __name__ == "__main__":
    raise SystemExit(main())
