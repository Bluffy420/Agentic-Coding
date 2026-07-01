"""Git tool wrapper.

Thin convenience layer over the ``git`` CLI scoped to the target repository.
Used by the CommitAgent. All operations are no-ops (returning a clear message)
when the workdir is not a git repository, so the pipeline still runs in
non-git projects.
"""
from __future__ import annotations

from typing import List, Optional

from langchain_core.tools import StructuredTool

from .shell import Shell


class Git:
    def __init__(self, workdir: str):
        self.workdir = workdir
        self.shell = Shell(workdir, timeout=120)

    def is_repo(self) -> bool:
        res = self.shell.run("git rev-parse --is-inside-work-tree")
        return res.ok and "true" in res.stdout.lower()

    def init(self) -> str:
        return self.shell.run_text("git init")

    def status(self) -> str:
        return self.shell.run_text("git status --short")

    def diff(self, staged: bool = False, limit: int = 16000) -> str:
        cmd = "git diff --cached" if staged else "git diff"
        return self.shell.run(cmd).stdout[:limit]

    def add_all(self) -> str:
        return self.shell.run_text("git add -A")

    def commit(self, message: str) -> Optional[str]:
        """Stage everything and commit. Returns the new SHA, or None on failure."""
        if not self.is_repo():
            return None
        self.add_all()
        # Skip if nothing is staged.
        if self.shell.run("git diff --cached --quiet").ok:
            return None
        # Use -F - to safely pass multi-line messages via stdin.
        import subprocess

        try:
            proc = subprocess.run(
                ["git", "commit", "-F", "-", "--no-verify"],
                cwd=self.workdir,
                input=message,
                text=True,
                capture_output=True,
                timeout=120,
            )
            if proc.returncode != 0:
                return None
        except Exception:  # noqa: BLE001
            return None
        sha = self.shell.run("git rev-parse --short HEAD")
        return sha.stdout.strip() if sha.ok else None

    def current_sha(self) -> str:
        res = self.shell.run("git rev-parse --short HEAD")
        return res.stdout.strip() if res.ok else ""

    def as_tools(self) -> List[StructuredTool]:
        return [
            StructuredTool.from_function(
                self.status, name="GitStatusTool",
                description="Show short git status of the repo."),
            StructuredTool.from_function(
                lambda message: str(self.commit(message)), name="GitTool",
                description="Stage all changes and commit. Args: message."),
        ]
