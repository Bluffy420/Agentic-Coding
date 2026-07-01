"""/stop — request a graceful stop of a running pipeline.

`/run`/`/resume` block the calling terminal for the whole pipeline run, so
this command is meant to be issued from a *different* shell/kiro session
pointed at the same project. It sets a flag in the project's database; the
running ``python main.py`` process checks that flag between agent steps
(see ``agentic.graph.nodes``), and when it sees the flag it saves a
checkpoint of its current progress and exits cleanly. Pick the project back
up any time with ``/resume``.

Because the flag is only checked between nodes, the stop takes effect within
one agent step rather than instantly. To stop immediately, use Ctrl-C in the
terminal actually running the pipeline instead — that path is checkpointed
the same way.
"""
from __future__ import annotations

from typing import List

from ...memory import Database
from ..context import CliContext
from ..dispatch import command


@command("stop", "request a graceful stop of a running pipeline", "/stop")
def stop_cmd(args: List[str], ctx: CliContext) -> int:
    if not ctx.has_db():
        print(f"No pipeline database at {ctx.db_path()}. Nothing is running.")
        return 1
    db = Database(ctx.db_path())
    try:
        db.kv_set("stop_requested", "1")
    finally:
        db.close()
    print("Stop requested.")
    print("If a pipeline is running against this project, it will checkpoint "
          "and exit at its next step boundary.")
    print("Resume later with /resume.")
    return 0
