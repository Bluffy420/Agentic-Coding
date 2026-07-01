"""MemoryAgent.

Runs after a milestone is committed. It:
- marks the milestone complete (in the DB and the graph state),
- generates and stores a milestone summary and an updated repository summary,
- saves a checkpoint of the graph state.

It then hands control back to the Planner, which selects the next milestone or
declares the project finished.
"""
from __future__ import annotations

from .base import BaseAgent
from ..memory import checkpoints, summaries

SUMMARY_SYSTEM = """You are MemoryAgent. Summarise what was accomplished in this
milestone for future context: key files added/changed, important design
decisions, and any follow-ups. Be concise (under 150 words). Plain text."""

REPO_SYSTEM = """You are MemoryAgent. Given the repository file tree and the
prior repository summary, produce an updated concise summary of what this
project currently is and contains (under 200 words). Plain text."""


class MemoryAgent(BaseAgent):
    role = "memory_model"
    name = "memory"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        if milestone:
            if state.get("skip_milestone"):
                self._skip_milestone(state, milestone)
            elif state.get("force_accept") or state.get("ignore_tests"):
                # Operator overrode the gate at the repair-budget prompt:
                # finalize as complete even though a gate is still failing.
                self._finalize_milestone(state, milestone, overridden=True)
            elif self._has_outstanding_failure(state):
                self._block_milestone(state, milestone)
            else:
                self._finalize_milestone(state, milestone)

        # These are single-milestone overrides from the escalation gate;
        # don't let them leak into the next milestone.
        for flag in ("force_accept", "ignore_tests", "skip_milestone",
                     "repair_budget_bonus"):
            state.pop(flag, None)

        # Checkpoint the state so an interrupted run can resume.
        checkpoints.save(self.db, state, label=f"after:{milestone or 'init'}")
        state["phase"] = "memory"
        return state

    # ------------------------------------------------------------------
    @staticmethod
    def _has_outstanding_failure(state: dict) -> bool:
        return (
            state.get("last_review", {}).get("passed") is False
            or state.get("last_test", {}).get("passed") is False
            or state.get("last_lint", {}).get("passed") is False
        )

    def _block_milestone(self, state: dict, milestone: str) -> None:
        self.db.set_milestone_status(milestone, "blocked")
        summaries.set_milestone_summary(
            self.db, milestone,
            "BLOCKED after exhausting repair attempts. Outstanding failures: "
            f"review={state.get('last_review', {}).get('passed')}, "
            f"tests={state.get('last_test', {}).get('passed')}, "
            f"lint={state.get('last_lint', {}).get('passed')}.",
        )
        self.record("blocked", milestone=milestone,
                    detail="repair budget exhausted")
        state.setdefault("history", []).append(
            f"Memory marked '{milestone}' BLOCKED (repair budget exhausted)."
        )

    def _skip_milestone(self, state: dict, milestone: str) -> None:
        self.db.set_milestone_status(milestone, "skipped")
        summaries.set_milestone_summary(
            self.db, milestone,
            "SKIPPED by operator at the repair-budget gate.",
        )
        self.record("skipped", milestone=milestone,
                    detail="operator chose 'skip' at the repair-budget gate")
        state.setdefault("history", []).append(
            f"Memory marked '{milestone}' SKIPPED (operator choice)."
        )

    def _finalize_milestone(self, state: dict, milestone: str, overridden: bool = False) -> None:
        self.db.set_milestone_status(milestone, "complete")
        completed = state.setdefault("completed_milestones", [])
        if milestone not in completed:
            completed.append(milestone)

        artifacts = self.db.artifacts_for(milestone)
        file_list = "\n".join(f"- {a['action']}: {a['path']}" for a in artifacts)
        ms_summary = self.think(
            SUMMARY_SYSTEM,
            f"Milestone: {milestone}\n"
            f"Description: {state.get('milestone_description','')}\n"
            f"Files:\n{file_list}\n"
            f"Review: {state.get('last_review', {}).get('notes','')}\n"
            f"Tests: {state.get('last_test', {}).get('framework','')} "
            f"passed={state.get('last_test', {}).get('passed')}\n",
        )
        ms_summary = ms_summary or file_list
        if overridden:
            note = (
                " tests/lint ignored" if state.get("ignore_tests")
                else " accepted despite failing gates"
            )
            ms_summary += f"\n\n[Committed via operator override at the repair-budget gate —{note}.]"
        summaries.set_milestone_summary(self.db, milestone, ms_summary)

        # Refresh the rolling repo summary.
        tree = self.ctx.fs.tree()
        prior = summaries.get_repo_summary(self.db) or "(none)"
        repo_summary = self.think(
            REPO_SYSTEM,
            f"Prior summary:\n{prior}\n\nCurrent tree:\n{tree}\n",
        )
        if repo_summary:
            summaries.set_repo_summary(self.db, repo_summary)

        self.record("finalized", milestone=milestone,
                    detail=f"complete; {len(artifacts)} artifacts"
                    + (" (operator override)" if overridden else ""))
        state.setdefault("history", []).append(
            f"Memory finalized '{milestone}' "
            f"(complete{', operator override' if overridden else ''})."
        )
