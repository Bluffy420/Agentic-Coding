"""Tool subsystem: filesystem, shell, git, tests and lint.

:class:`Toolbox` bundles one instance of each tool, all rooted at the same
target repository, so agents receive a single object to work with.
"""
from __future__ import annotations

from typing import List

from langchain_core.tools import StructuredTool

from .filesystem import FileSystem
from .shell import Shell
from .git import Git
from .tests import TestRunner
from .lint import Linter


class Toolbox:
    def __init__(self, workdir: str, protected: List[str] | None = None, timeout: int = 600):
        self.workdir = workdir
        self.fs = FileSystem(workdir, protected=protected)
        self.shell = Shell(workdir, timeout=timeout)
        self.git = Git(workdir)
        self.tests = TestRunner(workdir)
        self.lint = Linter(workdir)

    def langchain_tools(self) -> List[StructuredTool]:
        """Every tool as a LangChain StructuredTool (for agent executors)."""
        tools: List[StructuredTool] = []
        tools.extend(self.fs.as_tools())
        tools.extend(self.shell.as_tools())
        tools.extend(self.git.as_tools())
        tools.extend(self.tests.as_tools())
        tools.extend(self.lint.as_tools())
        return tools


__all__ = ["Toolbox", "FileSystem", "Shell", "Git", "TestRunner", "Linter"]
