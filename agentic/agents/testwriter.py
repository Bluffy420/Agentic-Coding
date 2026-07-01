"""TestWriterAgent — writes tests independently of the implementation pass.

The original pipeline had no dedicated test author: the implementor emitted
``tests/test_*.py`` in the same blind pass as the production code, so tests and
code shared the same blind spots (and were often the wrong framework, or covered
only one of several required functions). This agent decouples the two — it runs
*after* the reviewer passes, sees the architect's required interfaces and the
milestone acceptance criteria, and writes tests in the project's real framework
that exercise those contracts. Failing tests then route back to the implementor.

It is intentionally conservative: it only writes test files (never touches
production code), respects protected paths, and skips silently when the project
has no detectable test convention so it can't wedge non-test projects.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

from .base import BaseAgent
from ..memory import summaries

_PY_BODY = """You are TestWriterAgent. Write a SINGLE pytest test module for the milestone below.

MANDATORY RULES:
1. Output ONLY the raw Python file content. No markdown fences, no commentary.
2. Use pytest style: plain `def test_*()` functions with `assert`. Do NOT use unittest.TestCase.
3. Import the modules under test by their real import path (see EXISTING FILES / interfaces).
4. Write at least one focused test per REQUIRED interface listed below — cover them ALL, not just one.
5. Tests must assert real, checkable behaviour tied to the acceptance criteria — no trivial `assert True`.
6. Do NOT modify production code. Only emit the test module."""

_JS_BODY = """You are TestWriterAgent. Write a SINGLE test file for the milestone below in the project's existing test framework (jest or node:test — match EXISTING FILES).

MANDATORY RULES:
1. Output ONLY the raw file content. No markdown fences, no commentary.
2. Use CommonJS require() to import the modules under test (no ES import).
3. Write at least one focused test per REQUIRED interface listed below — cover them ALL.
4. Tests must assert real behaviour tied to the acceptance criteria — no trivial assertions.
5. Do NOT modify production code. Only emit the test file."""


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        lines = t.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines)
    return t


class TestWriterAgent(BaseAgent):
    # Falls back to implementor_model when testwriter_model is unset (model_for
    # already degrades gracefully), so pre-existing configs keep working.
    role = "testwriter_model"
    name = "testwriter"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        # Only write tests when the tester gate is active and the stack is testable.
        if not self.cfg.run_tests:
            state["phase"] = "testwrite:skipped"
            return state

        lang = self.ctx.brief.stack().get("language", "unknown")
        target = self._test_target(state, lang)
        if not target:
            self.record("skipped", milestone=milestone, detail="no testable target")
            state["phase"] = "testwrite:skipped"
            return state

        path, body_rules = target
        interfaces = self._interface_lines(state)
        existing = self.ctx.fs.read_file(path) if self.ctx.fs.exists(path) else ""
        ctx_block = summaries.context_block(self.db, milestone)

        system = self.brief_prefix() + "\n\n" + body_rules
        user = (
            f"Milestone: {milestone}\n"
            f"Description: {state.get('milestone_description', '')}\n"
            f"Acceptance criteria: {state.get('milestone_acceptance', '')}\n\n"
            f"REQUIRED interfaces to test (cover every one):\n{interfaces or '  (infer from acceptance)'}\n\n"
            f"{ctx_block}\n\n"
            + (f"EXISTING TEST FILE {path} (extend, keep passing tests):\n```\n{existing}\n```\n\n"
               if existing else "")
            + f"Now write the complete content of {path}:"
        )
        content = _strip_fences(self.think(system, user))
        if not content.strip():
            self.record("skipped", milestone=milestone, detail="empty test output")
            state["phase"] = "testwrite:empty"
            return state

        # Deterministic import-safety pass: a test that doesn't import the module
        # under test fails with NameError/ModuleNotFound regardless of how good
        # the assertions are. For Python, ensure the symbols it references are
        # imported; prepend a best-effort import if missing.
        if lang == "Python":
            content = self._ensure_python_imports(content, state)

        try:
            action = self.ctx.fs.write_file(path, content)
            self.db.record_artifact(
                milestone, path,
                "created" if str(action).startswith("created") else "modified",
            )
            # Make the new test visible to the brief and to the tester run.
            self.ctx.invalidate_brief()
            self.record("wrote_tests", milestone=milestone, detail=path)
            state.setdefault("history", []).append(
                f"TestWriter wrote tests at '{path}' for '{milestone}'."
            )
        except (PermissionError, ValueError) as exc:
            self.record("blocked", milestone=milestone, detail=f"{path}: {exc}")
        state["phase"] = "testwrite"
        return state

    # ------------------------------------------------------------------
    def _interface_lines(self, state: dict) -> str:
        lines: List[str] = []
        for spec in (state.get("architecture", {}) or {}).get("files", []) or []:
            for iface in spec.get("interfaces") or []:
                lines.append(f"  - {iface}  (from {spec.get('path', '?')})")
        return "\n".join(lines)

    def _ensure_python_imports(self, content: str, state: dict) -> str:
        """Guarantee the test imports the symbols it tests (root-cause guard).

        A test that references ``to_money`` but never imports it dies on
        NameError before any assertion runs — the most common test-writer
        failure. We collect the required interface names + their source module,
        and prepend a ``from <module> import <names>`` for any name the test
        uses but neither imports nor defines locally.
        """
        import re

        # Map module import path -> set of public symbols, from the architecture.
        wanted: dict = {}
        for spec in (state.get("architecture", {}) or {}).get("files", []) or []:
            path = spec.get("path") or ""
            if not path.endswith(".py") or "test" in path.lower():
                continue
            module = path[:-3].replace("/", ".").replace("\\", ".").strip(".")
            names = set()
            for iface in spec.get("interfaces") or []:
                m = re.match(r"\s*([A-Za-z_]\w*)", str(iface))
                if m:
                    names.add(m.group(1))
            # Also pull any top-level def/class names actually in the written file.
            if self.ctx.fs.exists(path):
                src = self.ctx.fs.read_file(path) or ""
                names.update(re.findall(r"^(?:def|class)\s+(\w+)", src, re.M))
            if names:
                wanted.setdefault(module, set()).update(names)

        if not wanted:
            return content

        missing_lines: List[str] = []
        for module, names in wanted.items():
            # Names referenced in the test body.
            used = {n for n in names if re.search(rf"\b{re.escape(n)}\b", content)}
            if not used:
                continue
            # Already imported (any form) or defined locally? then skip.
            already = set()
            for n in used:
                if re.search(rf"(?:import\s+{re.escape(n)}\b"
                             rf"|import\s+[^\n]*\b{re.escape(n)}\b"
                             rf"|from\s+{re.escape(module)}\s+import[^\n]*\b{re.escape(n)}\b"
                             rf"|^(?:def|class)\s+{re.escape(n)}\b)", content, re.M):
                    already.add(n)
            need = sorted(used - already)
            if need:
                missing_lines.append(f"from {module} import {', '.join(need)}")

        if not missing_lines:
            return content
        header = "\n".join(missing_lines)
        self.record("import_fix", detail=header[:300])
        # Insert after a leading module docstring if present, else at the top.
        return header + "\n" + content

    def _test_target(self, state: dict, lang: str):
        """Choose (test_path, prompt_rules) for the changed code, or None."""
        changed: List[str] = state.get("changed_files", []) or []
        if lang == "Python":
            # Pick the first non-test python source we just changed.
            src = next(
                (c for c in changed
                 if c.endswith(".py")
                 and "test" not in os.path.basename(c).lower()),
                None,
            )
            if not src:
                return None
            base = os.path.splitext(os.path.basename(src))[0]
            path = f"tests/test_{base}.py"
            return path, _PY_BODY
        if lang == "JavaScript":
            src = next(
                (c for c in changed
                 if c.endswith(".js")
                 and ".test." not in c and ".spec." not in c),
                None,
            )
            if not src:
                return None
            base = os.path.splitext(os.path.basename(src))[0]
            path = f"tests/{base}.test.js"
            return path, _JS_BODY
        return None
