"""ReviewerAgent — inspects changed files with full project context."""
from __future__ import annotations

import re
from typing import Dict, List

from .base import BaseAgent
from ..brief import ProjectBrief
from ..memory import summaries

_REVIEW_BODY = """You are ReviewerAgent. Review the files written for this milestone.

Check specifically for:
1. HALLUCINATIONS — require() calls to modules that do NOT appear in EXISTING FILES above and are not npm packages
2. BROKEN EXPORTS — functions listed in "interfaces" that are missing from module.exports / not defined
3. LOGIC BUGS — obvious incorrect behaviour relative to the milestone acceptance criteria
4. STYLE VIOLATIONS — code that uses ES import/export instead of CommonJS require/module.exports
5. MISSING IMPLEMENTATION — stubs, TODOs, empty function bodies

Do NOT fail for minor style nits, formatting, or subjective preferences.

Return ONLY this JSON (no markdown fences):
{
  "passed": true or false,
  "issues": ["specific actionable problem description", ...],
  "notes": "1 sentence overall assessment"
}

Set passed=false ONLY for real bugs, missing exports, or hallucinated requires."""


def _interface_name(spec: str) -> str:
    """Pull the bare symbol name from an interface spec like ``add(a, b): int``."""
    m = re.match(r"\s*([A-Za-z_$][\w$]*)", str(spec))
    return m.group(1) if m else ""


class ReviewerAgent(BaseAgent):
    role = "review_model"
    name = "reviewer"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        changed: List[str] = state.get("changed_files", []) or []

        # Upstream failures already captured — pass straight back to implementor.
        if self._upstream_failed(state):
            state["last_review"] = {
                "passed": False,
                "issues": ["Upstream test/lint failures must be fixed first."],
                "notes": "deferred to upstream feedback",
            }
            state["phase"] = "review:deferred"
            return state

        # Map each changed file to the interfaces the architect required of it.
        required = self._required_interfaces(state)

        bodies = []
        for path in changed[:15]:
            if self.ctx.fs.exists(path):
                content = self.ctx.fs.read_file(path)
                want = required.get(path)
                hdr = f"### FILE: {path}"
                if want:
                    hdr += "\nREQUIRED interfaces (must all be present): " + ", ".join(want)
                bodies.append(f"{hdr}\n{content}")
        if not bodies:
            state["last_review"] = {"passed": True, "issues": [], "notes": "no changes"}
            state["phase"] = "review:empty"
            return state

        # Deterministic pre-check: compare actual exports against required
        # interfaces. The small LLM reviewer is lenient and historically passed
        # incomplete code (only pytest caught it); this gate does not depend on
        # the model's judgement.
        missing = self._missing_exports(changed, required)
        # Second gate: functions named in the milestone ACCEPTANCE/DESCRIPTION
        # that the architect forgot to list as interfaces. Catches the
        # under-specified-architect case (e.g. add()/subtract() omitted).
        missing += self._missing_from_acceptance(state, changed)

        files_block = "\n\n".join(bodies)
        system = self.brief_prefix() + "\n\n" + _REVIEW_BODY
        user = (
            f"Milestone: {milestone}\n"
            f"Acceptance criteria: {state.get('milestone_acceptance', '')}\n\n"
            f"Files to review:\n\n{files_block}\n\n"
            "Review thoroughly against the criteria above."
        )
        verdict = self.think_json(
            system, user,
            default={"passed": True, "issues": [], "notes": "review parse failed; passing"},
        )
        if not isinstance(verdict, dict):
            verdict = {"passed": True, "issues": [], "notes": "non-dict verdict"}
        verdict.setdefault("passed", True)
        verdict.setdefault("issues", [])

        # Force a fail for any missing required export, regardless of the LLM.
        if missing:
            verdict["passed"] = False
            verdict["issues"] = list(verdict.get("issues", [])) + [
                f"missing required export '{name}' in {path}"
                for path, name in missing
            ]
            verdict["notes"] = (
                (verdict.get("notes", "") + " ").strip()
                + f"[interface check: {len(missing)} required symbol(s) missing]"
            )

        state["last_review"] = verdict
        state["phase"] = "review"
        summaries.add_review_note(
            self.db, milestone,
            f"passed={verdict['passed']} issues={len(verdict.get('issues', []))}",
        )
        self.record(
            "passed" if verdict["passed"] else "failed",
            milestone=milestone,
            detail=str(verdict.get("issues", []))[:1200],
        )
        state.setdefault("history", []).append(
            f"Reviewer {'passed' if verdict['passed'] else 'flagged'} '{milestone}'."
        )
        return state

    # ------------------------------------------------------------------
    @staticmethod
    def _required_interfaces(state: dict) -> Dict[str, List[str]]:
        """path -> [interface symbol names] from the architect's file plan."""
        out: Dict[str, List[str]] = {}
        for spec in (state.get("architecture", {}) or {}).get("files", []) or []:
            path = spec.get("path")
            ifaces = spec.get("interfaces") or []
            if not path or not ifaces:
                continue
            names = [n for n in (_interface_name(i) for i in ifaces) if n]
            if names:
                out[path] = names
        return out

    def _missing_from_acceptance(self, state: dict, changed: List[str]) -> List[tuple]:
        """Flag function names in the acceptance/description that exist in no
        changed file — catches interfaces the architect failed to declare.

        Only ``name(`` call-shapes are mined (the reliable signal); common
        builtins/keywords are ignored to avoid false positives.
        """
        text = (str(state.get("milestone_acceptance", "")) + " "
                + str(state.get("milestone_description", "")))
        if not text.strip():
            return []
        # Candidate function names: identifiers immediately followed by '('.
        cands = set(re.findall(r"\b([a-z_][a-z0-9_]{2,})\s*\(", text))
        ignore = {
            "int", "str", "float", "bool", "list", "dict", "set", "tuple",
            "print", "len", "range", "open", "type", "isinstance", "super",
            "format", "round", "min", "max", "sum", "abs", "any", "all",
            "decimal", "datetime", "date", "require", "import", "return",
        }
        cands -= ignore
        if not cands:
            return []
        # Gather text of all changed files once.
        blobs = []
        for path in changed:
            if self.ctx.fs.exists(path):
                blobs.append(self.ctx.fs.read_file(path) or "")
        haystack = "\n".join(blobs)
        missing: List[tuple] = []
        for name in sorted(cands):
            # Present if defined (def/function) or referenced anywhere.
            if re.search(rf"\b(?:def|function)\s+{re.escape(name)}\b", haystack):
                continue
            if re.search(rf"\b{re.escape(name)}\b", haystack):
                continue
            missing.append(("(acceptance)", name))
        return missing

    def _missing_exports(
        self, changed: List[str], required: Dict[str, List[str]]
    ) -> List[tuple]:
        """Return (path, name) for each required interface absent from the file.

        Reuses :class:`ProjectBrief`'s export extraction so the check matches the
        same grounding signal the rest of the pipeline relies on.
        """
        missing: List[tuple] = []
        for path in changed:
            want = required.get(path)
            if not want or not self.ctx.fs.exists(path):
                continue
            content = self.ctx.fs.read_file(path) or ""
            exported = ProjectBrief._extract_exports(path, content)
            # Symbol counts as present if it's an export OR defined anywhere in
            # the file (covers Python defs and JS functions not in module.exports).
            present = set(re.findall(r"[A-Za-z_$][\w$]*", exported))
            for name in want:
                if name in present:
                    continue
                if re.search(rf"\b{re.escape(name)}\b", content):
                    continue
                missing.append((path, name))
        return missing

    @staticmethod
    def _upstream_failed(state: dict) -> bool:
        return (
            state.get("last_test", {}).get("passed") is False
            or state.get("last_lint", {}).get("passed") is False
        )
