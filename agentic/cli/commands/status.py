"""/status and /monitor — read the project's SQLite DB and show progress.

Generalises ``monitor_testbed.py`` (which hardcoded the testbed path) to any
project workdir. ``/status`` is a one-shot snapshot; ``/monitor`` re-renders on
an interval until Ctrl-C.
"""
from __future__ import annotations

import sqlite3
import time
from typing import List

from ..context import CliContext
from ..dispatch import command


def _render(db_path: str, n: int) -> None:
    con = sqlite3.connect(db_path, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.OperationalError:
        pass  # a live writer holds the WAL; rows are still readable

    print("=== MILESTONES ===")
    try:
        rows = list(con.execute(
            "SELECT name, status FROM milestones ORDER BY priority, id"))
        if not rows:
            print("  (no milestones yet — run the pipeline first)")
        done = sum(1 for r in rows if r["status"] == "complete")
        for r in rows:
            mark = {"complete": "[x]", "blocked": "[!]",
                    "in_progress": "[~]", "skipped": "[s]"}.get(r["status"], "[ ]")
            print(f"  {mark} {r['name']} ({r['status']})")
        if rows:
            print(f"  -- {done}/{len(rows)} complete")
    except sqlite3.OperationalError as exc:
        print(f"  (milestones table not ready: {exc})")

    print(f"\n=== LAST {n} EXECUTION EVENTS ===")
    try:
        rows = list(con.execute(
            "SELECT node, status, milestone, detail FROM execution_history "
            "ORDER BY id DESC LIMIT ?", (n,)))
        for r in reversed(rows):
            detail = (r["detail"] or "").replace("\n", " ")[:80]
            print(f"  {r['node']:<11} {r['status']:<11} "
                  f"{(r['milestone'] or '')[:22]:<22} {detail}")
        if not rows:
            print("  (no events yet)")
    except sqlite3.OperationalError as exc:
        print(f"  (history not ready: {exc})")
    con.close()


def _check_db(ctx: CliContext) -> bool:
    if not ctx.has_db():
        print(f"No pipeline database at {ctx.db_path()}.")
        print("Run the pipeline at least once (/run) to create it.")
        return False
    return True


@command("status", "show milestone progress + recent events", "/status [N_events]")
def status_cmd(args: List[str], ctx: CliContext) -> int:
    if not _check_db(ctx):
        return 1
    n = int(args[0]) if args and args[0].isdigit() else 25
    _render(ctx.db_path(), n)
    return 0


@command("monitor", "live-tail progress until Ctrl-C", "/monitor [interval_secs]")
def monitor_cmd(args: List[str], ctx: CliContext) -> int:
    if not _check_db(ctx):
        return 1
    interval = float(args[0]) if args and args[0].replace(".", "", 1).isdigit() else 5.0
    db_path = ctx.db_path()
    print(f"Monitoring {db_path} every {interval}s — Ctrl-C to stop.\n")
    try:
        while True:
            print("\033[2J\033[H", end="")  # clear screen
            print(f"[kiro monitor — {time.strftime('%H:%M:%S')}]")
            _render(db_path, 20)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0
