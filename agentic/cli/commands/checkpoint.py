"""/checkpoint — save a manual memory checkpoint of the project's current state.

Reuses the existing checkpoint machinery (:mod:`agentic.memory.checkpoints`).
A manual checkpoint snapshots the latest persisted graph state plus the live
milestone statuses, so you can mark a known-good point before experimenting.
"""
from __future__ import annotations

import time
from typing import List

from ...memory import Database, checkpoints
from ..context import CliContext
from ..dispatch import command


@command("checkpoint", "save a manual memory checkpoint", "/checkpoint [label]")
def checkpoint_cmd(args: List[str], ctx: CliContext) -> int:
    if not ctx.has_db():
        print(f"No pipeline database at {ctx.db_path()}.")
        print("Run the pipeline at least once (/run) before checkpointing.")
        return 1

    label = " ".join(args).strip() or f"manual-{time.strftime('%Y%m%d-%H%M%S')}"
    db = Database(ctx.db_path())
    try:
        # Start from the most recent auto checkpoint so a manual one is a
        # superset, then fold in the current milestone statuses.
        prior = checkpoints.restore(db) or {}
        milestones = db.all_milestones()
        prior["milestone_status"] = {m["name"]: m["status"] for m in milestones}
        prior["completed_milestones"] = [
            m["name"] for m in milestones if m["status"] == "complete"
        ]
        cid = db.save_checkpoint(label, prior)

        done = sum(1 for m in milestones if m["status"] == "complete")
        blocked = sum(1 for m in milestones if m["status"] == "blocked")
        print(f"Saved checkpoint #{cid} '{label}'.")
        print(f"  milestones: {done} complete, {blocked} blocked, "
              f"{len(milestones)} total")
    finally:
        db.close()
    return 0
