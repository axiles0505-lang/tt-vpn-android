"""Local operator check, never an authorization or credential issuer."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import stat
import time


def current(state, member, ticket):
    if not (re.fullmatch(r"[a-f0-9]{24}", member) and re.fullmatch(r"[a-f0-9]{32}", ticket)):
        return False
    # Operator-controlled parent; do not initialize, migrate or use a snapshot.
    db = state / "private-pilot.sqlite"
    for path, kind in ((state, stat.S_ISDIR), (db, stat.S_ISREG)):
        info = path.lstat()
        if not kind(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            return False
    with closing(sqlite3.connect(db.absolute().as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
        conn.execute("PRAGMA query_only=ON")
        return conn.execute("""SELECT 1 FROM pilot_member m JOIN pilot_review r ON m.id=r.member
               WHERE m.id=? AND r.ticket=? AND r.decision='approved' AND m.requested IS NOT NULL
               AND m.revoked=0 AND m.expires>?""", (member, ticket, int(time.time()))).fetchone() is not None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True, type=Path)
    parser.add_argument("member")
    parser.add_argument("ticket")
    args = parser.parse_args()
    try:
        ok = current(args.state_dir, args.member, args.ticket)
    except (OSError, sqlite3.Error):
        ok = False
    print("APPROVAL_CURRENT: verify device separately; no profile issued" if ok
          else "STOP: current matching approval not confirmed")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
