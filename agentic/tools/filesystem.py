"""Filesystem tools.

These are plain Python helpers plus thin LangChain ``StructuredTool`` wrappers.
Agents in this project call the Python helpers directly (they are easier to
drive deterministically than tool-calling), while the ``StructuredTool``
objects are exported so the framework remains compatible with LangChain agent
executors if desired.

All paths are resolved relative to a *workdir* (the target repository) and are
sandboxed: attempts to escape the workdir or touch a protected path raise.
"""
from __future__ import annotations

import os
import shutil
from typing import List, Optional

from langchain_core.tools import StructuredTool


class FileSystem:
    """Sandboxed filesystem operations rooted at ``workdir``."""

    def __init__(self, workdir: str, protected: Optional[List[str]] = None):
        self.workdir = os.path.abspath(workdir)
        self.protected = [os.path.normpath(p) for p in (protected or [])]

    # -- safety ---------------------------------------------------------
    def _resolve(self, path: str) -> str:
        """Resolve ``path`` against the workdir and guard against escapes."""
        full = path if os.path.isabs(path) else os.path.join(self.workdir, path)
        full = os.path.abspath(full)
        if os.path.commonpath([full, self.workdir]) != self.workdir:
            raise ValueError(f"Path escapes workdir: {path}")
        rel = os.path.relpath(full, self.workdir)
        norm = os.path.normpath(rel)
        for prot in self.protected:
            if norm == prot or norm.startswith(prot + os.sep):
                raise PermissionError(f"Protected path: {path}")
        return full

    # -- operations -----------------------------------------------------
    def read_file(self, path: str) -> str:
        full = self._resolve(path)
        if not os.path.exists(full):
            return f"ERROR: file not found: {path}"
        with open(full, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()

    def write_file(self, path: str, content: str) -> str:
        full = self._resolve(path)
        os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
        existed = os.path.exists(full)
        with open(full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        return f"{'modified' if existed else 'created'}: {path}"

    def append_file(self, path: str, content: str) -> str:
        full = self._resolve(path)
        os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
        with open(full, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        return f"appended: {path}"

    def list_directory(self, path: str = ".") -> str:
        full = self._resolve(path)
        if not os.path.isdir(full):
            return f"ERROR: not a directory: {path}"
        entries = []
        for name in sorted(os.listdir(full)):
            p = os.path.join(full, name)
            entries.append(f"{'d' if os.path.isdir(p) else 'f'} {name}")
        return "\n".join(entries) if entries else "(empty)"

    def move_file(self, src: str, dst: str) -> str:
        s, d = self._resolve(src), self._resolve(dst)
        os.makedirs(os.path.dirname(d) or ".", exist_ok=True)
        shutil.move(s, d)
        return f"moved: {src} -> {dst}"

    def delete_file(self, path: str) -> str:
        full = self._resolve(path)
        if os.path.isdir(full):
            shutil.rmtree(full)
            return f"deleted dir: {path}"
        if os.path.exists(full):
            os.remove(full)
            return f"deleted: {path}"
        return f"ERROR: not found: {path}"

    def exists(self, path: str) -> bool:
        try:
            return os.path.exists(self._resolve(path))
        except (ValueError, PermissionError):
            return False

    def tree(self, max_entries: int = 400, ignore: Optional[List[str]] = None) -> str:
        """Return a compact recursive listing of the repository."""
        ignore = ignore or [".git", ".venv", "__pycache__", "node_modules",
                             ".pytest_cache", ".ruff_cache", "storage"]
        lines: List[str] = []
        count = 0
        for root, dirs, files in os.walk(self.workdir):
            dirs[:] = [d for d in dirs if d not in ignore]
            rel_root = os.path.relpath(root, self.workdir)
            depth = 0 if rel_root == "." else rel_root.count(os.sep) + 1
            indent = "  " * depth
            if rel_root != ".":
                lines.append(f"{indent}{os.path.basename(root)}/")
            for f in sorted(files):
                lines.append(f"{indent}  {f}")
                count += 1
                if count >= max_entries:
                    lines.append(f"{indent}  ... (truncated)")
                    return "\n".join(lines)
        return "\n".join(lines) if lines else "(empty repository)"

    # -- LangChain tool wrappers ---------------------------------------
    def as_tools(self) -> List[StructuredTool]:
        return [
            StructuredTool.from_function(
                self.read_file, name="ReadFileTool",
                description="Read a UTF-8 text file. Args: path."),
            StructuredTool.from_function(
                self.write_file, name="WriteFileTool",
                description="Create or overwrite a file. Args: path, content."),
            StructuredTool.from_function(
                self.list_directory, name="ListDirectoryTool",
                description="List a directory's entries. Args: path."),
            StructuredTool.from_function(
                self.move_file, name="MoveFileTool",
                description="Move/rename a file. Args: src, dst."),
            StructuredTool.from_function(
                self.delete_file, name="DeleteFileTool",
                description="Delete a file or directory. Args: path."),
        ]
