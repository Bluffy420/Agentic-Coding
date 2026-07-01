"""TesterAgent.

Runs the project's test suite via the TestRunner tool (pytest or npm test),
records the outcome, and — when tests fail — asks the model to distil the raw
output into a concise, actionable failure summary that the Implementor can act
on. Failing tests route back to the Implementor.
"""
from __future__ import annotations

from .base import BaseAgent

DIGEST_SYSTEM = """You are TesterAgent. You are given raw test output that
contains failures. Summarise the failures concisely and actionably: which
tests failed and the root cause of each, in a few bullet points. Plain text."""


class TesterAgent(BaseAgent):
    role = "tester_model"
    name = "tester"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        if not self.cfg.run_tests:
            state["last_test"] = {"ran": False, "passed": True, "output": "tests disabled"}
            state["phase"] = "test:skipped"
            return state

        outcome = self.ctx.toolbox.tests.run()
        passed = outcome.passed
        output = outcome.output

        digest = output
        if outcome.ran and not passed:
            digest = self.think(DIGEST_SYSTEM, output[:12000]) or output[:4000]

        state["last_test"] = {
            "ran": outcome.ran,
            "passed": passed,
            "framework": outcome.framework,
            "output": digest,
        }
        state["phase"] = "test"
        self.record(
            "passed" if passed else "failed",
            milestone=milestone,
            detail=outcome.summary() + "\n" + digest[:1200],
        )
        state.setdefault("history", []).append(
            f"Tester: {outcome.summary()} for '{milestone}'."
        )
        return state
