"""PlannerAgent — reads PROJECT_PLAN.md and builds the milestone roadmap.

Every prompt is prefixed with the full ProjectBrief so the model has complete
knowledge of the existing codebase before it plans.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

from .base import BaseAgent

# Tight, directive prompt. No open-ended "think about what to do" —
# tell the model exactly what structure to produce and how.
_PLANNER_SYSTEM_BODY = """You are PlannerAgent. Your ONLY job is to decompose the PROJECT_PLAN.md into an ordered list of buildable milestones and return them as JSON.

RULES:
- Read the EXISTING FILES list above carefully. Do NOT plan to create files that already exist and are complete.
- Plan only what is MISSING or INCOMPLETE based on the file inventory above.
- Each milestone must be independently buildable (one or a few files).
- Use snake_case names, no spaces.
- List milestones in dependency order (lowest priority number = first to build).
- Dependencies must reference other milestone names in THIS list only.

Return ONLY this JSON (no markdown fences, no commentary):
{
  "milestones": [
    {
      "name": "snake_case_id",
      "title": "Human readable title",
      "description": "Exactly what files to create/modify and what each must implement",
      "priority": 1,
      "dependencies": [],
      "acceptance": "Concrete observable criteria — e.g. 'require(\"./module\") works, function X returns Y'"
    }
  ]
}"""


class PlannerAgent(BaseAgent):
    role = "planner_model"
    name = "planner"

    def run(self, state: dict) -> dict:
        if not state.get("roadmap"):
            self._bootstrap_roadmap(state)

        nxt = self.db.next_pending_milestone()
        if nxt is None:
            # Nothing pending — but a milestone may be blocked (from a bad LLM
            # pass) while later milestones depend on it. Give blocked milestones
            # a bounded number of fresh attempts before ending the run, so one
            # block doesn't silently abandon the rest of the project.
            revived = self.db.reset_blocked_for_retry(self.cfg.max_block_retries)
            if revived:
                self.record(
                    "block_retry",
                    detail=f"Re-queued {len(revived)} blocked milestone(s): {revived}",
                )
                self._append_history(
                    state, f"Planner re-queued blocked milestones: {revived}."
                )
                nxt = self.db.next_pending_milestone()

        if nxt is None:
            state["finished"] = True
            state["current_milestone"] = None
            state["phase"] = "planning:complete"
            self.record("complete", detail="No pending milestones remain.")
            self._append_history(state, "Planner: all milestones complete.")
            return state

        cap = self.cfg.max_milestones_per_run
        selected = int(state.get("selected_this_run", 0))
        if cap and selected >= cap:
            state["finished"] = True
            state["current_milestone"] = None
            state["phase"] = "planning:run_cap"
            self.record("run_cap", detail=f"Reached per-run cap of {cap} milestones.")
            self._append_history(state, f"Planner: per-run cap ({cap}) reached.")
            return state
        state["selected_this_run"] = selected + 1

        self.db.set_milestone_status(nxt["name"], "in_progress")
        state["current_milestone"] = nxt["name"]
        state["milestone_description"] = nxt.get("description", "")
        state["milestone_acceptance"] = nxt.get("acceptance", "")
        state["repair_attempts"] = 0
        state["repair_budget_bonus"] = 0
        state["force_accept"] = False
        state["ignore_tests"] = False
        state["skip_milestone"] = False
        state["finished"] = False
        state["phase"] = f"planning:selected:{nxt['name']}"
        for k in ("last_review", "last_test", "last_lint", "implementation"):
            state[k] = {}
        self.record("selected", milestone=nxt["name"], detail=nxt.get("title", ""))
        self._append_history(state, f"Planner selected milestone '{nxt['name']}'.")
        return state

    def _bootstrap_roadmap(self, state: dict) -> None:
        plan_text = state.get("plan_text") or self._read_plan()
        state["plan_text"] = plan_text
        if not plan_text.strip():
            self.record("error", detail="PROJECT_PLAN.md missing or empty.")
            state["roadmap"] = []
            return

        system = self.brief_prefix() + "\n\n" + _PLANNER_SYSTEM_BODY
        user = (
            "Decompose the following PROJECT_PLAN.md into a milestone roadmap.\n"
            "Remember: check EXISTING FILES above — skip files that are already complete.\n\n"
            f"PROJECT_PLAN.md:\n{plan_text}"
        )
        parsed = self.think_json(system, user, default={"milestones": []})
        milestones: List[Dict[str, Any]] = (
            parsed.get("milestones", []) if isinstance(parsed, dict) else []
        )
        if not milestones:
            milestones = self._heuristic_milestones(plan_text)

        roadmap: List[Dict[str, Any]] = []
        for i, m in enumerate(milestones):
            name = str(m.get("name") or f"milestone_{i+1}").strip().replace(" ", "_")
            priority = int(m.get("priority", i + 1))
            deps = [str(d) for d in m.get("dependencies", []) or []]
            self.db.upsert_milestone(
                name=name,
                description=str(m.get("description", m.get("title", ""))),
                priority=priority,
                dependencies=deps,
                acceptance=str(m.get("acceptance", "")),
                status="pending",
            )
            roadmap.append({"name": name, "title": m.get("title", name),
                             "priority": priority, "dependencies": deps})

        roadmap.sort(key=lambda r: r["priority"])
        state["roadmap"] = roadmap
        state.setdefault("completed_milestones", [])
        self.db.add_summary("design", "roadmap", str(roadmap))
        self.record("roadmap", detail=f"{len(roadmap)} milestones planned.")
        self._append_history(state, f"Planner built roadmap with {len(roadmap)} milestones.")

    def _read_plan(self) -> str:
        path = self.cfg.plan_path(self.ctx.workdir)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                return fh.read()
        return ""

    @staticmethod
    def _heuristic_milestones(plan_text: str) -> List[Dict[str, Any]]:
        milestones: List[Dict[str, Any]] = []
        current = None
        for line in plan_text.splitlines():
            stripped = line.strip()
            if stripped.startswith("## ") or stripped.startswith("# "):
                title = stripped.lstrip("# ").strip()
                if not title:
                    continue
                name = "".join(
                    c if c.isalnum() else "_" for c in title.lower()
                ).strip("_")
                current = {
                    "name": name[:48] or f"milestone_{len(milestones)+1}",
                    "title": title,
                    "description": title,
                    "priority": len(milestones) + 1,
                    "dependencies": [milestones[-1]["name"]] if milestones else [],
                    "acceptance": "Implemented and tests pass.",
                }
                milestones.append(current)
            elif current and stripped:
                current["description"] += " " + stripped
        return milestones

    @staticmethod
    def _append_history(state: dict, msg: str) -> None:
        state.setdefault("history", []).append(msg)
