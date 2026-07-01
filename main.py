"""Agentic Pipeline entrypoint.

Run inside any repository:

    python main.py [--workdir PATH] [--plan PATH] [--config PATH]
                   [--max-milestones N] [--no-tests] [--no-lint]
                   [--no-commit] [--fresh] [--non-interactive] [--healthcheck]

It will:
  1. detect PROJECT_PLAN.md in the working directory,
  2. parse it into milestones (PlannerAgent),
  3. build the LangGraph workflow,
  4. execute milestones autonomously (debate -> judge -> architect ->
     implement -> review -> test -> lint -> commit -> memory), repairing
     failures and looping until every milestone is complete or blocked,
  5. persist all state to storage/memory.db, resuming cleanly if interrupted.

When a milestone exhausts its repair budget, and stdin is a TTY, the pipeline
pauses at an interactive gate (continue/retry/skip/ignore-tests/stop) instead
of silently blocking — see ``agentic/graph/gate.py``. Pass --non-interactive
to keep the old headless blocking behaviour. The run can also be stopped
gracefully from another shell via ``kiro /stop`` (or Ctrl-C in this one); both
paths checkpoint before exiting so ``kiro /resume`` picks up cleanly.
"""
from __future__ import annotations

import argparse
import os
import sys


def _load_dotenv() -> None:
    """Load .env from the pipeline repo root into os.environ (stdlib only).

    Values already in the environment take precedence — a real MISTRAL_API_KEY
    set via setx or export won't be overwritten by the file.
    """
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val


_load_dotenv()  # runs at import time so every code path picks up the secrets

from agentic.config import load_config
from agentic.llm import healthcheck
from agentic.memory import Database, checkpoints
from agentic.tools import Toolbox
from agentic.graph.state import AgentContext
from agentic.graph.workflow import build_workflow
from agentic.graph.gate import PipelineStopped
from agentic.agents import ResumeAgent


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Agentic Pipeline — local autonomous coder.")
    p.add_argument("--workdir", default=os.getcwd(), help="Target repository (default: cwd).")
    p.add_argument("--plan", default=None, help="Path to PROJECT_PLAN.md (overrides config).")
    p.add_argument("--config", default=None, help="Path to config.yaml.")
    p.add_argument("--max-milestones", type=int, default=None,
                   help="Process at most N milestones this run (0 = unlimited).")
    p.add_argument("--no-tests", action="store_true", help="Disable the tester gate.")
    p.add_argument("--no-lint", action="store_true", help="Disable the linter gate.")
    p.add_argument("--no-commit", action="store_true", help="Disable auto-commit.")
    p.add_argument("--fresh", action="store_true",
                   help="Ignore prior checkpoints/DB state and start clean.")
    p.add_argument("--non-interactive", action="store_true",
                   help="Never pause for operator input at the repair-budget "
                        "gate; block exhausted milestones automatically "
                        "(the pre-gate behaviour). Useful for CI/unattended runs.")
    p.add_argument("--interactive", action="store_true",
                   help="Force the repair-budget gate on, trusting the caller's "
                        "own isatty() check instead of this process's (set "
                        "automatically by `kiro /run` and `kiro /resume` when "
                        "kiro itself is running interactively — subprocess "
                        "stdio inheritance can misreport isatty() on Windows).")
    p.add_argument("--healthcheck", action="store_true",
                   help="Check Ollama connectivity and model availability, then exit.")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    workdir = os.path.abspath(args.workdir)

    cfg = load_config(args.config)

    # CLI overrides on top of config.
    if args.no_tests:
        cfg.execution["run_tests"] = False
    if args.no_lint:
        cfg.execution["run_linters"] = False
    if args.no_commit:
        cfg.execution["auto_commit"] = False
    if args.max_milestones is not None:
        cfg.execution["max_milestones_per_run"] = args.max_milestones
    if args.non_interactive:
        cfg.execution["interactive_gate"] = False
    elif args.interactive:
        cfg.execution["interactive_gate"] = True
        cfg.execution["assume_tty"] = True

    # -- healthcheck ----------------------------------------------------
    if args.healthcheck:
        info = healthcheck(cfg)
        print(f"Ollama @ {info['base_url']}: "
              f"{'reachable' if info['reachable'] else 'UNREACHABLE'}")
        if info.get("error"):
            print(f"  error: {info['error']}")
        for role, m in info.get("models", {}).items():
            mark = "ok" if m["available"] else "MISSING"
            print(f"  {role:18s} {m['model']:24s} [{mark}]")
        return 0 if info["reachable"] else 2

    # -- locate the plan ------------------------------------------------
    plan_path = args.plan or cfg.plan_path(workdir)
    if not os.path.exists(plan_path):
        print(f"ERROR: no PROJECT_PLAN.md found at {plan_path}")
        print("Create a PROJECT_PLAN.md describing the project, then re-run.")
        return 1
    with open(plan_path, "r", encoding="utf-8", errors="replace") as fh:
        plan_text = fh.read()

    # -- wire dependencies ---------------------------------------------
    db_path = cfg.database_path(workdir)
    if args.fresh and os.path.exists(db_path):
        os.remove(db_path)
    db = Database(db_path)
    toolbox = Toolbox(workdir, protected=cfg.protected, timeout=cfg.request_timeout)
    ctx = AgentContext(cfg, db, toolbox, workdir)

    # -- ollama reachability gate --------------------------------------
    info = healthcheck(cfg)
    if not info["reachable"]:
        print(f"ERROR: Ollama not reachable at {cfg.base_url}. "
              f"Start it (ollama serve) and pull the models. Detail: {info.get('error')}")
        db.close()
        return 2
    missing = [m["model"] for m in info["models"].values() if not m["available"]]
    if missing:
        print(f"WARNING: models not pulled: {sorted(set(missing))}. "
              f"Run `ollama pull <model>` for each.")

    # -- resume / seed state -------------------------------------------
    base_state = {
        "plan_text": plan_text,
        "history": [],
        "completed_milestones": [],
        "repair_attempts": 0,
        "finished": False,
    }
    if not args.fresh:
        base_state = ResumeAgent(ctx).restore(base_state)
    # Always (re)load the plan text from disk for this run.
    base_state["plan_text"] = plan_text

    # -- build and run --------------------------------------------------
    app = build_workflow(ctx)
    print(f"== Agentic Pipeline ==\n  repo:  {workdir}\n  plan:  {plan_path}\n  db:    {db_path}\n")

    # Stream (rather than a single blocking invoke()) so that if the run is
    # interrupted — via `kiro /stop`, which raises PipelineStopped at the next
    # node boundary, or a plain Ctrl-C — we still have the most recent state
    # in hand to checkpoint. `/resume` picks up from whatever was last saved.
    last_state = dict(base_state)
    try:
        for step_state in app.stream(
            base_state,
            config={"recursion_limit": cfg.graph_recursion_limit},
            stream_mode="values",
        ):
            last_state = step_state
    except PipelineStopped as exc:
        checkpoints.save(db, last_state, label=f"manual-stop:{exc.milestone or 'unknown'}")
        where = f" while working on '{exc.milestone}'" if exc.milestone else ""
        print(f"\nPipeline stopped{where}.")
        print("Progress has been checkpointed. Resume any time with:")
        print("  kiro> /resume")
        db.close()
        return 130
    except KeyboardInterrupt:
        checkpoints.save(db, last_state, label="manual-stop:interrupt")
        print("\nPipeline interrupted (Ctrl-C).")
        print("Progress has been checkpointed. Resume any time with:")
        print("  kiro> /resume")
        db.close()
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"\nPipeline halted with error: {exc!r}")
        db.close()
        return 3

    # -- report ---------------------------------------------------------
    _report(db, cfg)
    db.close()
    return 0


def _report(db: Database, cfg) -> None:
    milestones = db.all_milestones()
    done = [m for m in milestones if m["status"] == "complete"]
    blocked = [m for m in milestones if m["status"] == "blocked"]
    skipped = [m for m in milestones if m["status"] == "skipped"]
    pending = [
        m for m in milestones
        if m["status"] not in ("complete", "blocked", "skipped")
    ]

    print("\n" + "=" * 60)
    print(f"RESULT: {len(done)}/{len(milestones)} milestones complete.")
    for m in milestones:
        mark = {"complete": "[x]", "blocked": "[!]", "skipped": "[s]"}.get(m["status"], "[ ]")
        print(f"  {mark} {m['name']} ({m['status']})")
    if blocked:
        print(f"\n{len(blocked)} blocked milestone(s) need attention:")
        cap = cfg.max_block_retries
        for m in blocked:
            tries = db.block_retry_count(m["name"])
            note = " (retries exhausted)" if tries >= cap else f" ({tries}/{cap} retries used)"
            print(f"  [!] {m['name']}{note}")
    if skipped:
        print(f"\n{len(skipped)} milestone(s) skipped by operator:")
        for m in skipped:
            print(f"  [s] {m['name']}")
    if blocked or skipped:
        # Surface dependents that can never run while a dep stays blocked/skipped.
        stuck_names = {m["name"] for m in blocked} | {m["name"] for m in skipped}
        stranded = [
            m["name"] for m in pending
            if any(dep in stuck_names for dep in m["dependencies"])
        ]
        if stranded:
            print(f"  unreachable while blocked/skipped deps remain: {stranded}")
    if not pending and not blocked and not skipped:
        print("\nAll milestones complete. Project plan fully implemented.")
    print("=" * 60)


if __name__ == "__main__":
    sys.exit(main())
