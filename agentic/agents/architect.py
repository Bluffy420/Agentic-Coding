"""ArchitectAgent — produces a concrete file plan grounded in the project brief."""
from __future__ import annotations

import os
from typing import Any, Dict, List

from .base import BaseAgent
from ..memory import summaries

_ARCHITECT_BODY = """You are ArchitectAgent. Translate the chosen strategy into a concrete list of files to create or modify.

CRITICAL RULES:
- Check EXISTING FILES in PROJECT CONTEXT above. If a file already exists, set action to "modify", not "create".
- Every "path" MUST be a concrete filename with extension (e.g. "publisher.js"). NEVER a bare directory.
- PRESERVE the EXACT directory path given in the plan/milestone. If the plan says
  `pipeline/config.py`, the path MUST be `pipeline/config.py`, NOT `config.py`.
  Never flatten a file into the repo root when the plan placed it in a folder.
- Use paths relative to the repo root.
- require() only modules that appear in EXISTING FILES or are in node_modules.

Return ONLY this JSON (no markdown fences, no commentary):
{
  "files": [
    {
      "path": "relative/file.ext",
      "action": "create" or "modify",
      "responsibility": "exactly what this file does for this milestone",
      "interfaces": ["functionName(params): returnType", "..."]
    }
  ],
  "modules": ["logical module names"],
  "notes": "any cross-cutting notes"
}"""


class ArchitectAgent(BaseAgent):
    role = "architect_model"
    name = "architect"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        ctx_block = summaries.context_block(self.db, milestone)

        system = self.brief_prefix() + "\n\n" + _ARCHITECT_BODY
        user = (
            f"Milestone: {milestone}\n"
            f"Description: {state.get('milestone_description', '')}\n"
            f"Acceptance: {state.get('milestone_acceptance', '')}\n\n"
            f"Chosen strategy:\n{state.get('chosen_strategy', '')}\n\n"
            f"{ctx_block}\n\n"
            "Produce the file plan."
        )
        plan = self.think_json(system, user, default={"files": [], "modules": [], "notes": ""})
        if not isinstance(plan, dict):
            plan = {"files": [], "modules": [], "notes": ""}

        files: List[Dict[str, Any]] = plan.get("files", []) or []
        # Drop specs with no extension (bare directory names).
        files = [
            f for f in files
            if isinstance(f, dict)
            and f.get("path")
            and not str(f["path"]).rstrip().endswith(("/", "\\"))
            and os.path.splitext(str(f["path"]))[1]
        ]

        # Path fidelity: small models often flatten plan-specified directory
        # paths (e.g. plan says `pipeline/config.py`, model writes `config.py`).
        # Restore the directory prefix from the plan/milestone text when a
        # planned file's basename uniquely matches a path the plan specified.
        self._reconcile_paths(files, state)

        state["architecture"] = {
            "files": files,
            "modules": plan.get("modules", []),
            "notes": plan.get("notes", ""),
        }
        state["phase"] = "architect"
        summaries.add_design_decision(
            self.db, milestone,
            f"Architecture: {len(files)} files. {plan.get('notes', '')}"
        )
        self.record("designed", milestone=milestone, detail=f"{len(files)} files planned.")
        state.setdefault("history", []).append(
            f"Architect planned {len(files)} files for '{milestone}'."
        )
        return state

    def _reconcile_paths(self, files: List[Dict[str, Any]], state: dict) -> None:
        """Restore plan-specified directory prefixes onto flattened file paths.

        Small models frequently drop the directory (plan: ``pipeline/config.py``
        -> model: ``config.py``), scattering files into the repo root. We scan
        the plan + milestone text for directory-qualified paths and, when a
        planned file's basename maps to exactly one such path, rewrite it.
        """
        import re

        text = "\n".join([
            str(state.get("plan_text", "")),
            str(state.get("milestone_description", "")),
            str(state.get("milestone_acceptance", "")),
        ])
        # Paths in the plan that include a directory and a code-ish extension.
        candidates = re.findall(r"[\w./-]+/[\w.-]+\.[A-Za-z0-9]+", text)
        by_base: Dict[str, set] = {}
        for cand in candidates:
            cand = cand.strip().lstrip("./")
            base = os.path.basename(cand)
            by_base.setdefault(base, set()).add(cand)

        for spec in files:
            path = str(spec.get("path", ""))
            # Only fix flattened (no-directory) paths.
            if "/" in path or "\\" in path:
                continue
            matches = by_base.get(path)
            if matches and len(matches) == 1:
                fixed = next(iter(matches))
                if fixed != path:
                    spec["path"] = fixed
                    self.record(
                        "path_fix", milestone=state.get("current_milestone", ""),
                        detail=f"{path} -> {fixed}",
                    )
