"""DebaterAgentA and DebaterAgentB — strategy debate with full project context."""
from __future__ import annotations

from .base import BaseAgent
from ..memory import summaries

_PROPOSER_BODY = """You are DebaterAgentA. Propose a concrete implementation strategy for the milestone below.

Your proposal must be SPECIFIC to the actual project files listed in PROJECT CONTEXT above.
- Name the exact files you will create or modify.
- State which existing modules you will require() / import.
- Describe the key functions/classes and their signatures.
- Keep it under 250 words. Plain prose, no markdown headers."""

_CRITIC_BODY = """You are DebaterAgentB. Critique Strategy A and propose a better Strategy B.

Ground your critique in the actual project files listed in PROJECT CONTEXT above.
- Identify concrete risks or gaps in Strategy A.
- Name the exact alternative files/functions you would use instead.
- Keep it under 250 words. Plain prose, no markdown headers."""


class DebaterAgent(BaseAgent):
    role = "debater_model"

    def __init__(self, ctx, side: str = "a"):
        super().__init__(ctx)
        self.side = side.lower()
        self.name = f"debater_{self.side}"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        desc = state.get("milestone_description", "")
        accept = state.get("milestone_acceptance", "")
        ctx_block = summaries.context_block(self.db, milestone)

        if self.side == "a":
            system = self.brief_prefix() + "\n\n" + _PROPOSER_BODY
            user = (
                f"Milestone: {milestone}\n"
                f"Description: {desc}\n"
                f"Acceptance: {accept}\n\n"
                f"{ctx_block}\n\n"
                "Propose Strategy A."
            )
            strategy = self.think(system, user)
            state["strategy_a"] = strategy
            self.record("proposed", milestone=milestone, detail=strategy[:800])
        else:
            system = self.brief_prefix() + "\n\n" + _CRITIC_BODY
            user = (
                f"Milestone: {milestone}\n"
                f"Description: {desc}\n"
                f"Acceptance: {accept}\n\n"
                f"Strategy A:\n{state.get('strategy_a', '')}\n\n"
                f"{ctx_block}\n\n"
                "Critique Strategy A and present Strategy B."
            )
            strategy = self.think(system, user)
            state["strategy_b"] = strategy
            self.record("critiqued", milestone=milestone, detail=strategy[:800])

        state["phase"] = f"debate:{self.side}"
        state.setdefault("history", []).append(
            f"Debater {self.side.upper()} responded for '{milestone}'."
        )
        return state
