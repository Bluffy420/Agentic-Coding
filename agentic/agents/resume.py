"""ResumeAgent.

Restores an interrupted session. Invoked once at startup (before the graph
runs). It loads the most recent checkpoint, re-hydrates the parts of the state
that are safe to restore, and ensures any milestone left ``in_progress`` is
reset to ``pending`` so it gets picked up cleanly again.

Unlike the other agents this one is not a graph node; it is called directly by
``main.py`` to seed the initial state.
"""
from __future__ import annotations

from typing import Dict

from .base import BaseAgent
from ..memory import checkpoints


class ResumeAgent(BaseAgent):
    role = "memory_model"
    name = "resume"

    def restore(self, base_state: dict) -> dict:
        """Merge any saved checkpoint into ``base_state`` and return it."""
        # Reset stuck milestones so they are re-selectable.
        reset = 0
        for m in self.db.all_milestones():
            if m["status"] == "in_progress":
                self.db.set_milestone_status(m["name"], "pending")
                reset += 1

        saved = checkpoints.restore(self.db)
        if not saved:
            self.record("fresh", detail="No checkpoint; fresh start.")
            base_state.setdefault("history", []).append("Resume: fresh start.")
            return base_state

        # Restore safe fields; never resurrect a mid-flight current_milestone.
        for key in ("roadmap", "completed_milestones", "plan_text"):
            if saved.get(key):
                base_state[key] = saved[key]
        base_state["current_milestone"] = None
        base_state["finished"] = False

        completed = base_state.get("completed_milestones", [])
        self.record(
            "restored",
            detail=f"{len(completed)} milestones complete; reset {reset} in-progress.",
        )
        base_state.setdefault("history", []).append(
            f"Resume: restored checkpoint ({len(completed)} complete)."
        )
        return base_state

    def run(self, state: dict) -> dict:
        # Also usable as a graph node (no-op pass-through after restore).
        state["phase"] = "resume"
        return state
