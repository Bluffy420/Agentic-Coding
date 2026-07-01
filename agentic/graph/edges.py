"""Conditional routing functions for the workflow graph.

These are pure ``(state) -> next_node_name`` functions used by LangGraph
conditional edges. They implement loop-until-success with the reviewer as the
first gate and **all execution gates accumulated before any repair**:

    implementor -> reviewer -> testwriter -> tester -> linter -> reviewer -> committer

Repair loops:
- reviewer fails               -> implementor (cheap structural gate, fail fast)
- tester always continues to linter (collect both gate results)
- after linter, if tests OR lint failed -> implementor with COMBINED feedback

Accumulating test+lint feedback before repairing (rather than bouncing to the
implementor on the first failing gate) is what stops the historical thrash where
each repair fixed one gate and regressed another.

A repair budget (``max_repair_attempts`` from config) bounds the loop. When it
is exhausted, an interactive operator is given a chance to intervene via the
escalation gate (see :mod:`agentic.graph.gate`) — continue anyway, retry with
a bigger budget, skip the milestone, ignore the failing gates, or stop the
whole pipeline. Headless/non-interactive runs fall back to the original
behaviour: route to ``memory``, which marks the milestone *blocked*.
"""
from __future__ import annotations

from ..config import Config
from . import gate


def _exhausted(state: dict, cfg: Config) -> bool:
    budget = cfg.max_repair_attempts + int(state.get("repair_budget_bonus", 0))
    return int(state.get("repair_attempts", 0)) >= budget


def route_after_planner(state: dict) -> str:
    """Finished -> END; otherwise research prior art for the selected milestone."""
    if state.get("finished"):
        return "END"
    return "research"


def route_after_reviewer(state: dict, cfg: Config) -> str:
    """Reviewer is the first gate.

    Fail -> repair. Pass -> write tests then run the execution gates, unless
    tests and lint have already passed this round (re-review), in which case
    the milestone is done -> committer.
    """
    review = state.get("last_review", {}) or {}
    if review.get("passed") is False:
        if _exhausted(state, cfg):
            return gate.escalate(state, cfg, state.get("current_milestone", ""),
                                  phase="review")
        return "implementor"

    test = state.get("last_test", {}) or {}
    lint = state.get("last_lint", {}) or {}
    tests_ok = test.get("passed") is True or test.get("ran") is False
    lint_ok = lint.get("passed") is True or lint.get("ran") is False
    if test and lint and tests_ok and lint_ok:
        return "committer"
    return "testwriter"


def route_after_tester(state: dict) -> str:
    """Always continue to the linter so both gate results accumulate before a
    repair decision is made (see module docstring)."""
    return "linter"


def route_after_linter(state: dict, cfg: Config) -> str:
    """Final gate decision with both test and lint results in hand.

    If either failed, route ONCE to the implementor with combined feedback;
    otherwise re-review before committing.
    """
    test = state.get("last_test", {}) or {}
    lint = state.get("last_lint", {}) or {}
    test_failed = test.get("ran") and test.get("passed") is False
    lint_failed = lint.get("ran") and lint.get("passed") is False
    if test_failed or lint_failed:
        if _exhausted(state, cfg):
            return gate.escalate(state, cfg, state.get("current_milestone", ""),
                                  phase="test")
        return "implementor"
    # Tests and lint passed -> re-review before committing.
    return "reviewer"
