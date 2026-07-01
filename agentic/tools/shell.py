"""Shell command execution tool.

Runs commands inside the target repository with a timeout and captures
stdout/stderr. Used by the Tester and Lint agents and available to the
ShellTool LangChain wrapper.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import List, Optional

from langchain_core.tools import StructuredTool


@dataclass
class ShellResult:
    command: str
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    def combined(self, limit: int = 12000) -> str:
        out = f"$ {self.command}\n(exit {self.returncode})\n{self.stdout}"
        if self.stderr:
            out += f"\n--- stderr ---\n{self.stderr}"
        return out[:limit]


class Shell:
    """Run shell commands rooted at ``workdir``."""

    def __init__(self, workdir: str, timeout: int = 600):
        self.workdir = workdir
        self.timeout = timeout

    def run(
        self, command: str, timeout: Optional[int] = None, env: Optional[dict] = None
    ) -> ShellResult:
        try:
            proc = subprocess.run(
                command,
                cwd=self.workdir,
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout or self.timeout,
                env=env,
            )
            return ShellResult(command, proc.returncode, proc.stdout, proc.stderr)
        except subprocess.TimeoutExpired as exc:
            return ShellResult(
                command, 124, exc.stdout or "", f"TIMEOUT after {timeout or self.timeout}s"
            )
        except Exception as exc:  # noqa: BLE001
            return ShellResult(command, 1, "", f"ERROR: {exc}")

    def run_text(self, command: str, timeout: Optional[int] = None) -> str:
        return self.run(command, timeout=timeout).combined()

    def which(self, program: str) -> bool:
        """Best-effort check whether an executable is available."""
        import shutil

        return shutil.which(program) is not None

    def as_tools(self) -> List[StructuredTool]:
        return [
            StructuredTool.from_function(
                self.run_text, name="ShellTool",
                description="Run a shell command in the repo and return its output. Args: command."),
        ]
