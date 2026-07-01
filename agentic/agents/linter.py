"""LintAgent.

Runs black, ruff and eslint (with auto-fix) via the Linter tool. Auto-fixable
issues are corrected in place. Any remaining failures are recorded and route
back to the Implementor for a manual fix.
"""
from __future__ import annotations

from .base import BaseAgent

DIGEST_SYSTEM = """You are LintAgent. You are given linter output containing
issues that could not be auto-fixed. Summarise the remaining issues concisely
and actionably (file, line, rule, what to change). Plain text bullet points."""


class LintAgent(BaseAgent):
    role = "linter_model"
    name = "linter"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        if not self.cfg.run_linters:
            state["last_lint"] = {"ran": False, "passed": True, "output": "linters disabled"}
            state["phase"] = "lint:skipped"
            return state

        # First pass: auto-fix.
        outcome = self.ctx.toolbox.lint.run(fix=True)
        output = outcome.output
        passed = outcome.passed

        digest = output
        if outcome.ran and not passed:
            digest = self.think(DIGEST_SYSTEM, output[:10000]) or output[:4000]

        state["last_lint"] = {
            "ran": outcome.ran,
            "passed": passed,
            "tools": outcome.tools,
            "output": digest,
        }
        state["phase"] = "lint"
        self.record(
            "passed" if passed else "failed",
            milestone=milestone,
            detail=outcome.summary() + "\n" + digest[:1000],
        )
        state.setdefault("history", []).append(
            f"Linter: {outcome.summary()} for '{milestone}'."
        )
        return state
