"""Linter / formatter tools.

Wraps black, ruff and eslint. Each runner first checks the executable is
available; missing tools are reported as skipped rather than treated as
failures, so the pipeline runs in minimal environments. Auto-fix variants are
used where the tool supports them (``black``, ``ruff --fix``, ``eslint --fix``)
so the LintAgent can repair issues directly.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List

from langchain_core.tools import StructuredTool

from .shell import Shell, ShellResult


@dataclass
class LintOutcome:
    ran: bool
    passed: bool
    tools: List[str] = field(default_factory=list)
    output: str = ""

    def summary(self) -> str:
        if not self.ran:
            return "No linters run."
        return f"{'+'.join(self.tools)}: {'CLEAN' if self.passed else 'ISSUES'}"


class Linter:
    def __init__(self, workdir: str, timeout: int = 300):
        self.workdir = workdir
        self.shell = Shell(workdir, timeout=timeout)

    def _has_python(self) -> bool:
        for root, dirs, files in os.walk(self.workdir):
            dirs[:] = [d for d in dirs if d not in (".git", ".venv", "node_modules", "__pycache__", "storage")]
            if any(f.endswith(".py") for f in files):
                return True
        return False

    def _has_js(self) -> bool:
        return os.path.exists(os.path.join(self.workdir, "package.json"))

    # -- individual tools ----------------------------------------------
    def black(self, fix: bool = True) -> ShellResult:
        cmd = "python -m black ." if fix else "python -m black --check ."
        return self.shell.run(cmd)

    def ruff(self, fix: bool = True) -> ShellResult:
        cmd = "python -m ruff check . --fix" if fix else "python -m ruff check ."
        return self.shell.run(cmd)

    def eslint(self, fix: bool = True) -> ShellResult:
        cmd = "npx --no-install eslint . --fix" if fix else "npx --no-install eslint ."
        return self.shell.run(cmd)

    # -- orchestration --------------------------------------------------
    def run(self, fix: bool = True) -> LintOutcome:
        outputs: List[str] = []
        tools: List[str] = []
        passed = True
        ran = False

        if self._has_python():
            if self._tool_available("black"):
                ran = True
                tools.append("black")
                res = self.black(fix=fix)
                outputs.append(res.combined())
                passed = passed and res.ok
            if self._tool_available("ruff"):
                ran = True
                tools.append("ruff")
                res = self.ruff(fix=fix)
                outputs.append(res.combined())
                passed = passed and res.ok

        if self._has_js() and self.shell.which("npx"):
            res = self.eslint(fix=fix)
            # eslint returns non-zero when config is missing; only count real runs.
            if "couldn't find a configuration" not in res.stderr.lower() and \
               "couldn't find" not in res.stdout.lower():
                ran = True
                tools.append("eslint")
                outputs.append(res.combined())
                passed = passed and res.ok

        if not ran:
            return LintOutcome(False, True, [], "No linters available/applicable.")
        return LintOutcome(True, passed, tools, "\n\n".join(outputs))

    def _tool_available(self, module: str) -> bool:
        """Check a python module-based tool is importable/runnable."""
        return self.shell.run(f"python -c \"import {module}\"").ok

    def as_tools(self) -> List[StructuredTool]:
        return [
            StructuredTool.from_function(
                lambda: self.black().combined(), name="BlackTool",
                description="Run black formatter on the repo."),
            StructuredTool.from_function(
                lambda: self.ruff().combined(), name="RuffTool",
                description="Run ruff linter (with --fix) on the repo."),
            StructuredTool.from_function(
                lambda: self.eslint().combined(), name="ESLintTool",
                description="Run eslint (with --fix) on the repo."),
        ]
