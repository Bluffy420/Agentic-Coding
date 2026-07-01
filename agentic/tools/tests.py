"""Test-runner tools.

Detects the project type and runs the appropriate test command, capturing
pass/fail and failure detail for the TesterAgent. Supports pytest (Python) and
``npm test`` (Node). The runner is deliberately conservative: if no test setup
is detected it reports that cleanly rather than failing the pipeline.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional

from langchain_core.tools import StructuredTool

from .shell import Shell, ShellResult


@dataclass
class TestOutcome:
    ran: bool
    passed: bool
    framework: str
    output: str

    def summary(self) -> str:
        if not self.ran:
            return f"No tests run ({self.framework})."
        return f"{self.framework}: {'PASSED' if self.passed else 'FAILED'}"


class TestRunner:
    def __init__(self, workdir: str, timeout: int = 900):
        self.workdir = workdir
        self.shell = Shell(workdir, timeout=timeout)

    # -- detection ------------------------------------------------------
    def _has(self, *names: str) -> bool:
        return any(os.path.exists(os.path.join(self.workdir, n)) for n in names)

    def _has_python_tests(self) -> bool:
        if self._has("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini", "conftest.py"):
            return True
        for root, dirs, files in os.walk(self.workdir):
            dirs[:] = [d for d in dirs if d not in (".git", ".venv", "node_modules", "__pycache__")]
            for f in files:
                if f.startswith("test_") and f.endswith(".py"):
                    return True
                if f.endswith("_test.py"):
                    return True
        return False

    def _has_node_tests(self) -> bool:
        pkg = os.path.join(self.workdir, "package.json")
        if not os.path.exists(pkg):
            return False
        try:
            import json

            with open(pkg, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return "test" in data.get("scripts", {})
        except (OSError, ValueError):
            return False

    # -- execution ------------------------------------------------------
    def run_pytest(self) -> ShellResult:
        return self.shell.run("python -m pytest -q --no-header")

    def run_npm_test(self) -> ShellResult:
        return self.shell.run("npm test --silent")

    def run(self) -> TestOutcome:
        """Run whatever test framework is detected. Python takes precedence."""
        if self._has_python_tests() and self.shell.which("python"):
            res = self.run_pytest()
            # pytest exit 5 == "no tests collected"; treat as ran-but-empty pass.
            if res.returncode == 5:
                return TestOutcome(False, True, "pytest", res.combined())
            return TestOutcome(True, res.ok, "pytest", res.combined())
        if self._has_node_tests() and self.shell.which("npm"):
            res = self.run_npm_test()
            return TestOutcome(True, res.ok, "npm", res.combined())
        return TestOutcome(False, True, "none", "No test framework detected.")

    def as_tools(self) -> List[StructuredTool]:
        return [
            StructuredTool.from_function(
                lambda: self.run().output, name="PytestTool",
                description="Run the project's test suite (pytest or npm test) and return output."),
        ]
