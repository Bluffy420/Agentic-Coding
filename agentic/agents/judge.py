"""JudgeAgent — selects the best strategy with full project context."""
from __future__ import annotations

from .base import BaseAgent
from ..memory import summaries

_JUDGE_BODY = """You are JudgeAgent. Given two strategies for a milestone, pick the best one or synthesise both.

Base your decision on the actual project files shown in PROJECT CONTEXT above.
Prefer the strategy that:
- reuses existing modules rather than reimplementing them
- follows the code style visible in EXISTING FILES
- produces the fewest new files for the required functionality

Return ONLY this JSON (no markdown fences, no commentary):
{
  "decision": "A" or "B" or "synthesis",
  "rationale": "1-2 sentences",
  "final_strategy": "The concrete strategy to implement — name exact files, functions, require() calls"
}"""


class JudgeAgent(BaseAgent):
    role = "judge_model"
    name = "judge"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        system = self.brief_prefix() + "\n\n" + _JUDGE_BODY
        user = (
            f"Milestone: {milestone}\n"
            f"Description: {state.get('milestone_description', '')}\n\n"
            f"Strategy A:\n{state.get('strategy_a', '')}\n\n"
            f"Strategy B:\n{state.get('strategy_b', '')}\n\n"
            "Choose the best approach."
        )
        result = self.think_json(
            system, user,
            default={
                "decision": "B", "rationale": "Default to B.",
                "final_strategy": state.get("strategy_b", "") or state.get("strategy_a", ""),
            },
        )
        # The model occasionally returns a JSON list or a bare string instead of
        # the expected object. Coerce anything non-dict into a safe default so
        # the pipeline never crashes on a malformed judge response.
        if not isinstance(result, dict):
            # If it's a non-empty list of dicts, take the first dict.
            if isinstance(result, list):
                dicts = [r for r in result if isinstance(r, dict)]
                result = dicts[0] if dicts else {}
            else:
                result = {}
            if not result:
                result = {
                    "decision": "B",
                    "rationale": "Malformed judge output; defaulted to Strategy B.",
                    "final_strategy": state.get("strategy_b", "") or state.get("strategy_a", ""),
                }
        final = (
            result.get("final_strategy")
            or state.get("strategy_b", "")
            or state.get("strategy_a", "")
        )
        state["chosen_strategy"] = final
        state["phase"] = "judge"
        decision = result.get("decision", "B")
        rationale = result.get("rationale", "")
        summaries.add_design_decision(
            self.db, milestone, f"Decision: {decision}. {rationale}\n\n{final}"
        )
        self.record("decided", milestone=milestone, detail=f"{decision}: {rationale}")
        state.setdefault("history", []).append(f"Judge chose {decision} for '{milestone}'.")
        return state
