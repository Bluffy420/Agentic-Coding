"""Monitor the testbed pipeline run by polling its SQLite DB.

Usage: python monitor_testbed.py
Reads the testbed memory.db (checkpointing the WAL first so we see live rows
written by the still-running pipeline process) and prints milestone status +
recent execution history.
"""
from __future__ import annotations

import sqlite3
import sys

DB = r"C:\Users\Shreshth Bhardwaj\Desktop\pipeline-testbed\storage\memory.db"


def main() -> int:
    con = sqlite3.connect(DB, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.OperationalError:
        pass  # live writer holds the WAL; rows still readable

    print("=== MILESTONES ===")
    try:
        for r in con.execute("SELECT name, status FROM milestones ORDER BY priority, id"):
            print(f"  [{r['status']:<11}] {r['name']}")
    except sqlite3.OperationalError as e:
        print(f"  (milestones not created yet: {e})")

    n = int(sys.argv[1]) if len(sys.argv) > 1 else 25
    print(f"\n=== LAST {n} EXECUTION EVENTS ===")
    try:
        rows = list(
            con.execute(
                "SELECT node, status, milestone, detail FROM execution_history "
                "ORDER BY id DESC LIMIT ?",
                (n,),
            )
        )
        for r in reversed(rows):
            detail = (r["detail"] or "").replace("\n", " ")[:90]
            print(f"  {r['node']:<11} {r['status']:<11} {(r['milestone'] or '')[:22]:<22} {detail}")
    except sqlite3.OperationalError as e:
        print(f"  (no history yet: {e})")
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
