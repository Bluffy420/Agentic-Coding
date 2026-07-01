"""FixPlannerAgent — Mistral diagnoses failures and writes exact fix instructions.

Runs before every implementor repair cycle. It receives the failed gate output,
the current file contents, and the acceptance criteria, and emits a structured
per-file fix plan with surgical, line-level instructions.

The implementor then follows those exact instructions instead of re-deriving
what to fix — removing guesswork and stopping the repair-loop thrash where the
7B model fixes one gate and regresses another.

On the first implementation pass (no gate failures yet) this agent is a no-op.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from .base import BaseAgent

_FIX_SYSTEM = """You are FixPlannerAgent. A code review or test run failed.
Your ONLY job is to produce EXACT, SURGICAL fix instructions.

RULES:
- Read the failure output and the file content carefully.
- For EACH file that needs changing, list the exact edits.
- Be specific: quote the exact line(s) to change and show the replacement.
- Do NOT rewrite whole files. Do NOT add unrequested features.
- Do NOT explain the background. Just state what to change and why in one line.
- If a failure is in a test file, fix the test import or assertion; do not change
  production code unless the production code is clearly wrong per the spec.

Return ONLY this JSON (no markdown fences):
{
  "files": [
    {
      "path": "relative/path.py",
      "changes": [
        {
          "find": "exact line(s) to replace (multi-line ok)",
          "replace": "exact replacement line(s)",
          "reason": "one-line reason"
        }
      ]
    }
  ],
  "summary": "one sentence: what was wrong and what the fix does"
}"""


class FixPlannerAgent(BaseAgent):
    # Uses the reviewer's model role (typically a cloud/reasoning model).
    # Override with fix_planner_model in config for a dedicated model.
    role = "fix_planner_model"
    name = "fix_planner"

    def run(self, state: dict) -> dict:
        # No-op on first implementation pass — only fires during repairs.
        if not self._has_failures(state):
            state["fix_plan"] = {}
            state["phase"] = "fix_plan:skipped"
            return state

        milestone = state.get("current_milestone", "")
        feedback = self._collect_feedback(state)
        files_block = self._read_changed_files(state)
        acceptance = state.get("milestone_acceptance", "")

        user = (
            f"Milestone: {milestone}\n"
            f"Acceptance criteria:\n{acceptance}\n\n"
            f"FAILURE OUTPUT:\n{feedback}\n\n"
            f"CURRENT FILE CONTENTS:\n{files_block}\n\n"
            "Produce the exact fix instructions."
        )
        raw = self.think(_FIX_SYSTEM, user)
        plan = self._parse_plan(raw)

        state["fix_plan"] = plan
        state["phase"] = "fix_plan"
        summary = plan.get("summary", "")
        self.record("planned", milestone=milestone, detail=summary[:500])
        state.setdefault("history", []).append(
            f"FixPlanner: {summary or 'fix instructions generated'}"
        )
        return state

    # ------------------------------------------------------------------
    @staticmethod
    def _has_failures(state: dict) -> bool:
        return any(
            state.get(k, {}).get("passed") is False
            for k in ("last_review", "last_test", "last_lint")
        )

    def _read_changed_files(self, state: dict) -> str:
        changed: List[str] = state.get("changed_files") or []
        parts: List[str] = []
        for path in changed[:10]:
            if self.ctx.fs.exists(path):
                content = self.ctx.fs.read_file(path) or ""
                parts.append(f"### {path}\n```\n{content[:3000]}\n```")
        return "\n\n".join(parts) or "(no files found)"

    @staticmethod
    def _collect_feedback(state: dict) -> str:
        parts: List[str] = []
        rev = state.get("last_review", {})
        if rev and rev.get("passed") is False:
            issues = "\n".join(f"  - {i}" for i in rev.get("issues", []))
            parts.append(f"REVIEW FAILURES:\n{issues}")
        test = state.get("last_test", {})
        if test and test.get("passed") is False:
            parts.append(f"TEST FAILURES:\n{test.get('output', '')[:3000]}")
        lint = state.get("last_lint", {})
        if lint and lint.get("passed") is False:
            parts.append(f"LINT FAILURES:\n{lint.get('output', '')[:2000]}")
        return "\n\n".join(parts) or "Unknown failure."

    @staticmethod
    def _parse_plan(raw: str) -> Dict[str, Any]:
        """Extract the JSON fix plan from model output."""
        import re
        text = raw.strip()
        # Strip markdown fences if present.
        m = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
        if m:
            text = m.group(1).strip()
        # Find first balanced { … }.
        start = text.find("{")
        if start == -1:
            return {"files": [], "summary": text[:200]}
        depth, end = 0, -1
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        candidate = text[start: end + 1] if end != -1 else text[start:]
        try:
            return json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            return {"files": [], "summary": raw[:200]}
