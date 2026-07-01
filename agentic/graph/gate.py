"""Interactive escalation gate.

Previously, once a milestone burned through ``max_repair_attempts`` it was
routed straight to :class:`~agentic.agents.memory.MemoryAgent` and silently
marked ``blocked``. This module intercepts that moment: if the process is
attached to an interactive terminal (and the config allows it), it pauses and
asks the operator what to do next instead of just giving up.

Kept deliberately dependency-light (state + config only) so it can be called
directly from the routing functions in :mod:`agentic.graph.edges`.
"""
from __future__ import annotations

import sys

from ..config import Config


class PipelineStopped(BaseException):
    """Raised when the operator stops the run from the gate (or Ctrl-C).

    Inherits from ``BaseException`` rather than ``Exception`` on purpose: the
    node wrapper in :mod:`agentic.graph.nodes` catches ``Exception`` to keep
    the graph alive on agent errors, and a deliberate stop must not be
    swallowed by that handler — it needs to propagate all the way up to
    ``main.py`` so the run can checkpoint and exit.
    """

    def __init__(self, milestone: str = ""):
        self.milestone = milestone
        super().__init__(f"Pipeline stopped at gate for milestone '{milestone}'.")


_PROMPT = """
{name}
status: blocked
attempts: {attempts}/{cap}

Continue anyway?

[y] continue
[r] retry
[s] skip
[i] ignore tests
[q] stop
"""


def _interactive_available(cfg: Config) -> bool:
    if not cfg.interactive_gate:
        return False
    if cfg.assume_tty:
        # kiro already confirmed *its own* stdin is a real terminal and
        # passed --interactive; trust that over this process's own isatty()
        # check, which is unreliable through a subprocess on Windows.
        return True
    try:
        return sys.stdin.isatty()
    except Exception:  # noqa: BLE001 - stdin can be weird under some runners
        return False


def escalate(state: dict, cfg: Config, milestone: str) -> str:
    """Handle a milestone that has exhausted its repair budget.

    Mutates ``state`` according to the operator's choice and returns the name
    of the routing target: ``"committer"``, ``"implementor"``, or ``"memory"``
    (all of which are already valid targets in the reviewer/linter conditional
    edge maps). May raise :class:`PipelineStopped`.

    If no interactive terminal is attached (or the config disables the gate,
    e.g. for unattended/CI runs), falls back to the original headless
    behaviour: route straight to ``memory``, which blocks the milestone.
    """
    if not _interactive_available(cfg):
        return "memory"

    attempts = int(state.get("repair_attempts", 0))
    cap = cfg.max_repair_attempts + int(state.get("repair_budget_bonus", 0))
    print(_PROMPT.format(name=milestone, attempts=attempts, cap=cap))

    while True:
        try:
            choice = input("> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            choice = "q"

        if choice in ("y", "continue"):
            state["force_accept"] = True
            state.setdefault("history", []).append(
                f"Gate: operator accepted '{milestone}' despite failing gates."
            )
            return "committer"

        if choice in ("r", "retry"):
            bonus = cfg.gate_retry_bonus
            state["repair_budget_bonus"] = (
                int(state.get("repair_budget_bonus", 0)) + bonus
            )
            state.setdefault("history", []).append(
                f"Gate: operator granted '{milestone}' {bonus} more repair "
                f"attempt(s)."
            )
            return "implementor"

        if choice in ("s", "skip"):
            state["skip_milestone"] = True
            state.setdefault("history", []).append(
                f"Gate: operator skipped '{milestone}'."
            )
            return "memory"

        if choice in ("i", "ignore", "ignore tests", "ignore_tests"):
            state["ignore_tests"] = True
            state.setdefault("history", []).append(
                f"Gate: operator chose to ignore test/lint failures for "
                f"'{milestone}'."
            )
            return "committer"

        if choice in ("q", "stop"):
            raise PipelineStopped(milestone)

        print("Please choose one of: y / r / s / i / q")
