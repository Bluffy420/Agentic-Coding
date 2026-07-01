"""Shared LangGraph state and an :class:`AgentContext` carrying the runtime
dependencies (config, database, toolbox) that every agent needs.

The state is a ``TypedDict`` used as the LangGraph channel schema. Only JSON-ish
values live in it so it can be checkpointed; the heavy dependencies live on the
``AgentContext`` which is closed over by the node callables.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict

from ..config import Config
from ..memory import Database
from ..tools import Toolbox
from ..brief import ProjectBrief


class PipelineState(TypedDict, total=False):
    # Plan / roadmap
    plan_text: str
    roadmap: List[Dict[str, Any]]          # ordered milestones with metadata
    completed_milestones: List[str]

    # Current milestone being worked
    current_milestone: Optional[str]
    milestone_description: str
    milestone_acceptance: str

    # Debate / design
    strategy_a: str
    strategy_b: str
    chosen_strategy: str
    architecture: Dict[str, Any]
    prior_art: str                         # digested existing-practice block
    fix_plan: Dict[str, Any]               # FixPlannerAgent's surgical instructions

    # Implementation results
    implementation: Dict[str, Any]         # {files: [...], notes: str}
    changed_files: List[str]

    # Review / test / lint feedback
    last_review: Dict[str, Any]            # {passed: bool, issues: [...]}
    last_test: Dict[str, Any]              # {ran, passed, output}
    last_lint: Dict[str, Any]              # {ran, passed, output}

    # Control
    phase: str                             # human-readable current phase
    repair_attempts: int
    route: str                             # last routing decision
    finished: bool
    selected_this_run: int                 # milestones selected this process run
    history: List[str]

    # Escalation gate (agentic.graph.gate) — set for the current milestone
    # only when the operator intervenes after the repair budget is exhausted;
    # MemoryAgent clears all four once the milestone is finalized/blocked.
    repair_budget_bonus: int                # extra attempts granted via "retry"
    force_accept: bool                      # "continue anyway" -> commit as-is
    ignore_tests: bool                      # "ignore tests" -> commit as-is
    skip_milestone: bool                    # "skip" -> mark skipped, move on


class AgentContext:
    """Runtime dependencies shared by all agents/nodes."""

    def __init__(self, config: Config, db: Database, toolbox: Toolbox, workdir: str):
        self.config = config
        self.db = db
        self.toolbox = toolbox
        self.workdir = workdir
        self._brief = ProjectBrief(workdir, max_chars=config.brief_char_budget)

    # Convenience proxies -------------------------------------------------
    @property
    def fs(self):
        return self.toolbox.fs

    @property
    def shell(self):
        return self.toolbox.shell

    @property
    def git(self):
        return self.toolbox.git

    @property
    def brief(self) -> ProjectBrief:
        return self._brief

    def invalidate_brief(self) -> None:
        """Call after the implementor writes new files so the brief is rebuilt."""
        self._brief.invalidate()
