"""ImplementorAgent — writes complete file content grounded in the project brief.

This is the most context-sensitive agent. Every call receives:
  - the full ProjectBrief (tech stack, all existing files + their exports)
  - the specific file's responsibility and required interfaces
  - existing content when modifying a file
  - concrete repair feedback when in repair mode

Small models produce proficient code when given this level of context.
"""
from __future__ import annotations

from typing import Any, Dict, List

from .base import BaseAgent
from ..memory import summaries

_IMPL_BODY = """You are ImplementorAgent. Write the COMPLETE content of ONE file.

MANDATORY RULES — follow every one, no exceptions:
1. Output ONLY the raw file content. No markdown fences, no ```js, no commentary before or after.
2. Write the COMPLETE file — every function, every export, fully implemented. No TODOs, no stubs, no "// implement later".
3. Use the exact language, style, and module system shown in PROJECT CONTEXT (CommonJS require/module.exports for JS; no ES import/export).
4. require() only from modules that appear in EXISTING FILES above or are listed dependencies.
5. When modifying an existing file, keep ALL existing logic intact and add/change only what the milestone requires.
6. Match the naming conventions visible in the code style sample above exactly.
7. Every public function must have a brief JSDoc / docstring comment."""

_REPAIR_BODY = """You are ImplementorAgent in REPAIR mode. Fix the file based on the failure feedback below.

MANDATORY RULES:
1. Output ONLY the complete corrected raw file content. No markdown fences, no commentary.
2. Fix EVERY issue listed in the feedback. Do not leave any problem unresolved.
3. Keep all existing correct logic intact — only change what the feedback identifies.
4. Respect the tech stack and style shown in PROJECT CONTEXT above."""

_REPAIR_WITH_PLAN_BODY = """You are ImplementorAgent in REPAIR mode.
A FixPlannerAgent has already diagnosed the failure and provided EXACT instructions.

MANDATORY RULES:
1. Output ONLY the complete corrected raw file content. No markdown fences, no commentary.
2. Apply the FIX INSTRUCTIONS EXACTLY as written — find the specified lines and replace them.
3. Keep ALL other code intact. Do not rewrite logic that was not mentioned in the instructions.
4. Respect the tech stack and style shown in PROJECT CONTEXT above."""


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        lines = t.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines)
    return t


class ImplementorAgent(BaseAgent):
    role = "implementor_model"
    name = "implementor"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        is_repair = self._has_feedback(state)
        if is_repair:
            state["repair_attempts"] = int(state.get("repair_attempts", 0)) + 1
            changed = self._repair(state, milestone)
        else:
            changed = self._implement(state, milestone)

        state["changed_files"] = changed
        state["implementation"] = {"files": changed, "repair": is_repair}
        state["phase"] = "implement:repair" if is_repair else "implement"
        for k in ("last_review", "last_test", "last_lint"):
            state[k] = {}
        # Invalidate brief so the next agent sees the newly written files.
        self.ctx.invalidate_brief()
        self.record(
            "repaired" if is_repair else "implemented",
            milestone=milestone,
            detail=f"{len(changed)} files written.",
        )
        state.setdefault("history", []).append(
            f"Implementor {'repaired' if is_repair else 'wrote'} "
            f"{len(changed)} files for '{milestone}'."
        )
        return state

    # ------------------------------------------------------------------
    def _implement(self, state: dict, milestone: str) -> List[str]:
        arch = state.get("architecture", ) or {}
        files: List[Dict[str, Any]] = arch.get("files", []) or []
        strategy = state.get("chosen_strategy", "")
        ctx_block = summaries.context_block(self.db, milestone)
        changed: List[str] = []

        for spec in files:
            path = spec.get("path")
            if not path:
                continue
            existing = ""
            if self.ctx.fs.exists(path):
                existing = self.ctx.fs.read_file(path)

            interfaces = "\n".join(
                f"  - {i}" for i in (spec.get("interfaces") or [])
            )
            action_word = "MODIFY (keep all existing code)" if existing else "CREATE"

            system = self.brief_prefix() + "\n\n" + _IMPL_BODY
            user = (
                f"Milestone: {milestone}\n"
                f"Action: {action_word} {path}\n"
                f"Responsibility: {spec.get('responsibility', '')}\n"
                f"Required functions/exports:\n{interfaces or '  (see responsibility)'}\n\n"
                f"Strategy context:\n{strategy}\n\n"
                f"{ctx_block}\n\n"
                + (f"EXISTING CONTENT OF {path} (preserve all of this, extend where needed):\n"
                   f"```\n{existing}\n```\n\n" if existing else "")
                + f"Now write the complete content of {path}:"
            )
            content = _strip_fences(self.think(system, user))
            if not content.strip():
                continue
            try:
                action = self.ctx.fs.write_file(path, content)
                changed.append(path)
                self.db.record_artifact(
                    milestone, path,
                    "created" if action.startswith("created") else "modified",
                )
            except (PermissionError, ValueError) as exc:
                self.record("blocked", milestone=milestone, detail=f"{path}: {exc}")
        return changed

    def _repair(self, state: dict, milestone: str) -> List[str]:
        fix_plan = state.get("fix_plan") or {}
        fix_files = {spec["path"]: spec for spec in fix_plan.get("files", [])}

        feedback = self._collect_feedback(state)
        targets = state.get("changed_files") or [
            f.get("path") for f in state.get("architecture", {}).get("files", [])
        ]
        targets = [t for t in targets if t]
        changed: List[str] = []

        for path in targets:
            existing = self.ctx.fs.read_file(path) if self.ctx.fs.exists(path) else ""

            if path in fix_files:
                # FixPlanner provided exact instructions — use the surgical prompt.
                changes = fix_files[path].get("changes", [])
                instructions = "\n".join(
                    f"- FIND:\n```\n{c.get('find','')}\n```\n"
                    f"  REPLACE WITH:\n```\n{c.get('replace','')}\n```\n"
                    f"  REASON: {c.get('reason','')}"
                    for c in changes
                )
                system = self.brief_prefix() + "\n\n" + _REPAIR_WITH_PLAN_BODY
                user = (
                    f"Milestone: {milestone}\n"
                    f"File: {path}\n\n"
                    f"CURRENT CONTENT:\n```\n{existing}\n```\n\n"
                    f"FIX INSTRUCTIONS (apply exactly):\n{instructions}\n\n"
                    f"Now write the complete corrected content of {path}:"
                )
            else:
                # No fix plan for this file — fall back to general feedback.
                system = self.brief_prefix() + "\n\n" + _REPAIR_BODY
                user = (
                    f"Milestone: {milestone}\n"
                    f"File: {path}\n\n"
                    f"CURRENT CONTENT:\n```\n{existing}\n```\n\n"
                    f"FAILURE FEEDBACK (fix all of these):\n{feedback}\n\n"
                    f"Now write the complete corrected content of {path}:"
                )

            content = _strip_fences(self.think(system, user))
            if not content.strip():
                continue
            try:
                self.ctx.fs.write_file(path, content)
                changed.append(path)
                self.db.record_artifact(milestone, path, "modified")
            except (PermissionError, ValueError) as exc:
                self.record("blocked", milestone=milestone, detail=f"{path}: {exc}")
        return changed

    # ------------------------------------------------------------------
    @staticmethod
    def _has_feedback(state: dict) -> bool:
        return any(
            state.get(k, {}).get("passed") is False
            for k in ("last_review", "last_test", "last_lint")
        )

    @staticmethod
    def _collect_feedback(state: dict) -> str:
        parts: List[str] = []
        rev = state.get("last_review", {})
        if rev and rev.get("passed") is False:
            issues = "\n".join(f"  - {i}" for i in rev.get("issues", []))
            parts.append(f"REVIEW FAILURES:\n{issues}")
        test = state.get("last_test", {})
        if test and test.get("passed") is False:
            parts.append(f"TEST FAILURES:\n{test.get('output', '')[:5000]}")
        lint = state.get("last_lint", {})
        if lint and lint.get("passed") is False:
            parts.append(f"LINT FAILURES:\n{lint.get('output', '')[:3000]}")
        return "\n\n".join(parts) or "Unspecified failures; improve correctness and completeness."
