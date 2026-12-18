"""Offline logical archive for invited pilot intake; never backs up access credentials."""
import argparse
from contextlib import closing
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile

from private_pilot import Pilot

FORMAT = "tt-private-pilot-intake-history-v1"
LIMIT = 4 * 1024 * 1024


def check(ok):
    if not ok:
        raise ValueError("invalid private pilot archive, path or checksum")


def private(path, directory=False):
    st = path.lstat()
    check((stat.S_ISDIR if directory else stat.S_ISREG)(st.st_mode)
          and st.st_uid == os.geteuid() and st.st_mode & 0o077 == 0)


def decode(raw):
    check(len(raw) <= LIMIT)
    doc = json.loads(raw)
    check(type(doc) is dict and set(doc) == {"format", "historical_requests"}
          and doc["format"] == FORMAT and type(doc["historical_requests"]) is list)
    seen = set()
    for row in doc["historical_requests"]:
        check(type(row) is list and len(row) == 3)
        ticket, at, decision = row
        check(type(ticket) is str and re.fullmatch("[a-f0-9]{32}",ticket) and ticket not in seen
              and type(at) is int and 0 <= at < 2**63 and decision in ("pending","approved","retry"))
        seen.add(ticket)
    return doc


def save(state, output):
    private(state, True)
    source = state / "private-pilot.sqlite"
    private(source)
    private(output.parent, True)
    with closing(sqlite3.connect(source.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute("""SELECT r.ticket,m.requested,r.decision FROM pilot_review r
                    JOIN pilot_member m ON r.member=m.id WHERE m.requested IS NOT NULL AND m.revoked=0
                    ORDER BY r.ticket LIMIT 50001""").fetchall()
    check(len(rows) <= 50000)
    raw = json.dumps({"format": FORMAT,"historical_requests": rows}, separators=(",",":")).encode()
    decode(raw)
    # Link only a fully written file, and never replace an existing snapshot.
    with tempfile.NamedTemporaryFile(dir=output.parent) as tmp:
        tmp.write(raw)
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name, output)
    return hashlib.sha256(raw).hexdigest()


def restore(snapshot, expected, target):
    private(snapshot)
    private(target.parent, True)
    with snapshot.open("rb") as f:
        raw = f.read(LIMIT+1)
    check(re.fullmatch("[0-9a-f]{64}",expected)
          and hmac.compare_digest(expected,hashlib.sha256(raw).hexdigest()))
    doc = decode(raw)
    # Fresh state only. The history is not a live SQLite table, queue or allowlist.
    target.mkdir(mode=0o700, exist_ok=False)
    history = target / "history-only.json"
    with os.fdopen(os.open(history, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),"wb") as out:
        out.write(raw)
    dbpath = target / "private-pilot.sqlite"
    os.close(os.open(dbpath,os.O_CREAT | os.O_EXCL | os.O_WRONLY,0o600))
    Pilot(dbpath)
    return len(doc["historical_requests"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("save")
    s.add_argument("state",type=Path)
    s.add_argument("archive",type=Path)
    r = sub.add_parser("restore-quarantined")
    r.add_argument("archive",type=Path)
    r.add_argument("sha256")
    r.add_argument("new_state",type=Path)
    args = parser.parse_args()
    if args.command == "save":
        print(save(args.state,args.archive))
    else:
        print("Historical rows only; no active members:",restore(args.archive,args.sha256,args.new_state))


if __name__ == "__main__":
    main()
