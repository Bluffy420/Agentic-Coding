"""/init and /plan — scaffold and inspect a project for the pipeline.

/init creates a PROJECT_PLAN.md template + storage/ in the workdir so a brand
new project is ready for /run. /plan validates the existing plan and previews
the milestones a heuristic parse would extract.
"""
from __future__ import annotations

import os
from typing import List

from ...agents.planner import PlannerAgent
from ..context import CliContext
from ..dispatch import command

_TEMPLATE = """# PROJECT PLAN

## Goal
Describe in one paragraph what this project should become.

## Tech stack
- Language / runtime:
- Key libraries:
- Tests: (pytest / jest / ...)

## Milestones
Describe the work as an ordered list. Each heading below becomes a milestone;
be concrete about which files to create and what each must do.

## 1. <first milestone title>
What files to create/modify and the concrete acceptance criteria
(e.g. "module X exports function Y(a, b) returning Z; tests cover Y").

## 2. <second milestone title>
...
"""

_SAMPLE_MARKER = "<first milestone title>"


@command("init", "scaffold PROJECT_PLAN.md + storage/ here", "/init [--force]")
def init_cmd(args: List[str], ctx: CliContext) -> int:
    force = "--force" in args
    plan_path = os.path.join(ctx.workdir, "PROJECT_PLAN.md")
    if os.path.exists(plan_path) and not force:
        print(f"PROJECT_PLAN.md already exists at {plan_path}. "
              f"Use /init --force to overwrite.")
        return 1
    with open(plan_path, "w", encoding="utf-8") as fh:
        fh.write(_TEMPLATE)
    os.makedirs(os.path.join(ctx.workdir, "storage"), exist_ok=True)
    print(f"Scaffolded {plan_path} and storage/.")
    print("Edit PROJECT_PLAN.md with your real milestones, then /run.")
    return 0


@command("plan", "validate + preview the project plan", "/plan")
def plan_cmd(args: List[str], ctx: CliContext) -> int:
    plan_path = os.path.join(ctx.workdir, "PROJECT_PLAN.md")
    if not os.path.exists(plan_path):
        print(f"No PROJECT_PLAN.md in {ctx.workdir}. Use /init to scaffold one.")
        return 1
    with open(plan_path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    if not text.strip():
        print("PROJECT_PLAN.md is empty.")
        return 1
    if _SAMPLE_MARKER in text:
        print("WARNING: PROJECT_PLAN.md still contains the unedited template "
              "placeholders. Fill in real milestones before running.")

    milestones = PlannerAgent._heuristic_milestones(text)
    print(f"PROJECT_PLAN.md OK ({len(text)} chars).")
    print(f"Heuristic milestone preview ({len(milestones)} found — the planner "
          f"LLM may refine these):")
    for i, m in enumerate(milestones, 1):
        print(f"  {i:>2}. {m['name']}  — {m['title'][:60]}")
    return 0
