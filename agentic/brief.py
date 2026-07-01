"""ProjectBrief -- rich, pre-computed context injected into every agent prompt.

Small models (7B) perform proficiently when given an explicit, structured
briefing rather than being asked to reason out context on their own. This
module scans the target repository once at startup and produces a dense
text block that every agent receives verbatim at the top of its system prompt.

The brief covers:
  - tech stack (language, runtime, frameworks, DB, test runner)
  - every existing file with a one-line description and key exports
  - project purpose and naming conventions
  - strict output rules tailored to the detected stack
  - code style hints extracted from the actual code

On a small (6 GB) GPU the context window is tight (``num_ctx: 16000`` in
``config.6gb.yaml``). A large file inventory would crowd out the actual task, so
``ProjectBrief`` accepts a soft ``max_chars`` budget: the stack, style and rules
sections are always kept, and the file inventory is truncated with a
``(N more files omitted)`` marker when the assembled brief would exceed it.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

# Maximum chars to read per file when building descriptions.
_READ_LIMIT = 6000
# Default soft budget for the assembled brief (chars). 0 = unlimited.
# Overridden per-run from config (``ollama.brief_char_budget``).
_DEFAULT_BRIEF_BUDGET = 0
# Files to skip entirely.
_SKIP_NAMES = {
    "__pycache__", "node_modules", ".git", ".venv", "storage",
    ".pytest_cache", ".ruff_cache", "dist", "build", "coverage",
}
_SKIP_EXTS = {".pyc", ".pyo", ".map", ".min.js", ".lock", ".log"}


class ProjectBrief:
    """Builds and caches a rich context string for the target repository."""

    def __init__(self, workdir: str, max_chars: int = _DEFAULT_BRIEF_BUDGET):
        self.workdir = os.path.abspath(workdir)
        #: soft char budget for the assembled brief (0 = unlimited)
        self.max_chars = int(max_chars or 0)
        self._brief: Optional[str] = None
        self._stack: Optional[Dict[str, Any]] = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def text(self) -> str:
        """Return the full brief text (cached after first call)."""
        if self._brief is None:
            self._brief = self._build()
        return self._brief

    def stack(self) -> Dict[str, Any]:
        if self._stack is None:
            self._stack = self._detect_stack()
        return self._stack

    def invalidate(self) -> None:
        """Clear the cache after the implementor writes new files."""
        self._brief = None
        self._stack = None

    # ------------------------------------------------------------------
    # Stack detection
    # ------------------------------------------------------------------
    def _detect_stack(self) -> Dict[str, Any]:
        stack: Dict[str, Any] = {
            "language": "unknown",
            "runtime": "unknown",
            "frameworks": [],
            "db": [],
            "test_runner": "unknown",
            "linter": [],
            "package_manager": "unknown",
            "entry_points": [],
        }
        files = self._list_files()
        names = {os.path.basename(f).lower() for f in files}
        exts = {os.path.splitext(f)[1].lower() for f in files}

        # Language / runtime
        if "package.json" in names:
            stack["language"] = "JavaScript"
            stack["runtime"] = "Node.js"
            stack["package_manager"] = "npm"
            pkg = self._read_rel("package.json")
            if pkg:
                deps = self._extract_json_keys(pkg, ("dependencies", "devDependencies"))
                if "express" in deps or "fastify" in deps:
                    stack["frameworks"].append("Express/Fastify")
                if "better-sqlite3" in deps or "sqlite3" in deps:
                    stack["db"].append("SQLite (better-sqlite3)")
                if "mongoose" in deps or "mongodb" in deps:
                    stack["db"].append("MongoDB")
                if "pg" in deps or "postgres" in deps:
                    stack["db"].append("PostgreSQL")
                if "jest" in deps:
                    stack["test_runner"] = "jest"
                elif "mocha" in deps:
                    stack["test_runner"] = "mocha"
                if "eslint" in deps:
                    stack["linter"].append("eslint")
                if "prettier" in deps:
                    stack["linter"].append("prettier")
                # entry
                main = self._extract_json_value(pkg, "main") or "index.js"
                stack["entry_points"].append(main)
        elif '.js' in exts or '.mjs' in exts:
            # JS project without package.json yet -- infer stack from file contents
            stack['language'] = 'JavaScript'
            stack['runtime'] = 'Node.js'
            stack['package_manager'] = 'npm'
            for f in files[:12]:
                if not f.endswith('.js'):
                    continue
                fc = self._read_abs(f) or ''
                if 'better-sqlite3' in fc and 'SQLite (better-sqlite3)' not in stack['db']:
                    stack['db'].append('SQLite (better-sqlite3)')
                if ('require("express")' in fc or "require('express')" in fc):
                    if not any('Express' in x for x in stack['frameworks']):
                        stack['frameworks'].append('Express')
        elif ".py" in exts:
            stack["language"] = "Python"
            stack["runtime"] = "Python 3"
            stack["package_manager"] = "pip"
            if "pyproject.toml" in names:
                stack["package_manager"] = "pip/pyproject"
            if any("fastapi" in (self._read_rel(f) or "").lower()
                   for f in files if f.endswith(".py")):
                stack["frameworks"].append("FastAPI")
            elif any("flask" in (self._read_rel(f) or "").lower()
                     for f in files if f.endswith((".py",))):
                stack["frameworks"].append("Flask")
            if "pytest.ini" in names or "conftest.py" in names:
                stack["test_runner"] = "pytest"
            if any(f.endswith("requirements.txt") for f in files):
                req = self._read_rel("requirements.txt") or ""
                if "sqlalchemy" in req.lower():
                    stack["db"].append("SQLAlchemy/SQL")
                if "sqlite" in req.lower():
                    stack["db"].append("SQLite")

        return stack

    # ------------------------------------------------------------------
    # Brief assembly
    # ------------------------------------------------------------------
    def _build(self) -> str:
        stack = self.stack()
        files = self._list_files()
        file_entries = self._describe_files(files)

        lang = stack["language"]
        runtime = stack["runtime"]
        frameworks = ", ".join(stack["frameworks"]) or "none"
        db = ", ".join(stack["db"]) or "none"
        test_runner = stack["test_runner"]
        linters = ", ".join(stack["linter"]) or "none"
        pkg_mgr = stack["package_manager"]

        # Code style hints from first sizeable source file
        style_hint = self._extract_style_hint(files, lang)

        sections: List[str] = []

        # 1. Stack summary
        sections.append(
            f"## PROJECT TECH STACK\n"
            f"Language    : {lang}\n"
            f"Runtime     : {runtime}\n"
            f"Frameworks  : {frameworks}\n"
            f"Database    : {db}\n"
            f"Test runner : {test_runner}\n"
            f"Linters     : {linters}\n"
            f"Pkg manager : {pkg_mgr}"
        )

        # 2. File inventory (trimmed to the brief budget if one is set).
        if file_entries:
            sections.append(
                "## EXISTING FILES IN REPOSITORY\n"
                + self._fit_inventory(file_entries, sections)
            )

        # 3. Code style
        if style_hint:
            sections.append(f"## CODE STYLE (match exactly)\n{style_hint}")

        # 4. Hard rules per language
        sections.append(self._hard_rules(stack))

        return "\n\n".join(sections)

    def _fit_inventory(self, file_entries: List[str], other_sections: List[str]) -> str:
        """Join the file inventory, truncating the tail to honour ``max_chars``.

        The stack/style/rules sections are always kept in full; only the file
        list is trimmed, since on a 16k window a long inventory is what crowds
        out the actual task. Returns the (possibly truncated) inventory body.
        """
        full = "\n".join(file_entries)
        if not self.max_chars:
            return full
        # Budget left for the inventory after the always-kept sections + headers.
        overhead = sum(len(s) for s in other_sections) + 400
        budget = self.max_chars - overhead
        if budget <= 0 or len(full) <= budget:
            return full
        kept: List[str] = []
        used = 0
        for i, entry in enumerate(file_entries):
            if used + len(entry) + 1 > budget:
                omitted = len(file_entries) - i
                kept.append(f"  ... ({omitted} more files omitted to fit context)")
                break
            kept.append(entry)
            used += len(entry) + 1
        return "\n".join(kept)

    def _describe_files(self, files: List[str]) -> List[str]:
        entries: List[str] = []
        for f in sorted(files):
            rel = os.path.relpath(f, self.workdir).replace("\\", "/")
            content = self._read_abs(f)
            desc = self._one_liner(rel, content)
            exports = self._extract_exports(rel, content)
            line = f"  {rel:<38s} -- {desc}"
            if exports:
                line += f"\n{'':42s}  exports: {exports}"
            entries.append(line)
        return entries

    @staticmethod
    def _one_liner(rel: str, content: str) -> str:
        """Infer a one-line purpose from filename + first docstring/comment."""
        if not content:
            return "(empty)"
        # First comment line
        for line in content.splitlines()[:12]:
            stripped = line.strip()
            if stripped.startswith(("//", "#", "/*", "*", '"""', "'''")):
                text = stripped.lstrip('/"\'*# ').strip()
                if len(text) > 8:
                    return text[:90]
        # Fallback: filename
        base = os.path.splitext(os.path.basename(rel))[0].replace("_", " ")
        return base

    @staticmethod
    def _balanced_span(text: str, open_idx: int) -> str:
        """Return the substring of the balanced ``{...}`` starting at ``open_idx``.

        ``open_idx`` must point at the opening brace. Returns the inner content
        (without the outer braces), or ``""`` if unbalanced.
        """
        depth = 0
        for i in range(open_idx, len(text)):
            ch = text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[open_idx + 1 : i]
        return ""

    @staticmethod
    def _top_level_keys(block: str) -> List[str]:
        """Pull top-level member names from an object-literal or class body.

        Handles every CommonJS member shape at brace-depth 0:
          - ``key: value``        (classic property)
          - ``method(args) {``    (method shorthand / class method)
          - ``shorthand,``        (ES2015 shorthand property)
          - ``get name()`` / ``async name()`` / ``static name()`` (modifiers)
        Names nested inside deeper braces/parens/brackets are ignored.
        """
        keys: List[str] = []
        depth = 0
        i = 0
        n = len(block)
        # leading modifiers to skip before the real member name
        mod = re.compile(r"(?:async|static|get|set|\*)\s+")
        while i < n:
            ch = block[i]
            if ch in "{[(":
                depth += 1
                i += 1
                continue
            if ch in "}])":
                depth -= 1
                i += 1
                continue
            if depth == 0:
                rest = block[i:]
                skip = mod.match(rest)
                if skip and (i == 0 or block[i - 1] in ",{ \n\t"):
                    i += skip.end()
                    continue
                # member name followed by ':' (prop), '(' (method),
                # ',' or end (shorthand)
                m = re.match(r"([A-Za-z_$][\w$]*)\s*([:(,]|$)", rest)
                if m and (i == 0 or block[i - 1] in ",{ \n\t"):
                    keys.append(m.group(1))
                    i += m.end(1)
                    continue
            i += 1
        return keys

    @classmethod
    def _extract_exports(cls, rel: str, content: str) -> str:
        """Extract top-level exports/functions for JS or Python.

        Handles the common CommonJS shapes that the previous naive regex missed:
          - ``module.exports = { a, b: ..., c }`` (multi-line, any size)
          - ``module.exports = ident;`` resolved to ``const ident = { ... }``
            or ``class Ident { method() ... }`` defined elsewhere in the file
          - ``module.exports.X`` / ``exports.X``
        """
        if not content:
            return ""
        names: List[str] = []
        if rel.endswith(".js"):
            # 1. module.exports = { ... }  -> balanced span, top-level keys
            m = re.search(r"module\.exports\s*=\s*\{", content)
            if m:
                names += cls._top_level_keys(cls._balanced_span(content, m.end() - 1))

            # 2. module.exports.X / exports.X
            names += re.findall(r"module\.exports\.(\w+)\s*=", content)
            names += re.findall(r"^\s*exports\.(\w+)\s*=", content, re.M)

            # 3. module.exports = ident;  -> resolve ident's definition
            m = re.search(r"module\.exports\s*=\s*([A-Za-z_$][\w$]*)\s*;", content)
            if m:
                ident = m.group(1)
                obj = re.search(
                    rf"(?:const|let|var)\s+{re.escape(ident)}\s*=\s*\{{", content
                )
                if obj:
                    names += cls._top_level_keys(
                        cls._balanced_span(content, obj.end() - 1)
                    )
                cls_def = re.search(
                    rf"class\s+{re.escape(ident)}\b[^{{]*\{{", content
                )
                if cls_def:
                    body = cls._balanced_span(content, cls_def.end() - 1)
                    names += cls._top_level_keys(body)
        elif rel.endswith(".py"):
            names = re.findall(r"^(?:def|class)\s+(\w+)", content, re.M)
        # dedupe (preserve order) and drop noise keywords
        names = [n for n in dict.fromkeys(names) if n not in ("constructor",)]
        combined = ", ".join(names)
        return combined[:600] if combined else ""

    @staticmethod
    def _extract_style_hint(files: List[str], lang: str) -> str:
        """Pull a short style example from the first sizeable source file."""
        target_ext = ".js" if lang == "JavaScript" else ".py"
        for f in files:
            if f.endswith(target_ext):
                try:
                    with open(f, "r", encoding="utf-8", errors="replace") as fh:
                        lines = fh.readlines()
                    if len(lines) > 15:
                        sample = "".join(lines[:25]).strip()
                        return sample[:800]
                except OSError:
                    continue
        return ""

    @staticmethod
    def _hard_rules(stack: Dict[str, Any]) -> str:
        lang = stack["language"]
        if lang == "JavaScript":
            return (
                "## OUTPUT RULES -- JAVASCRIPT\n"
                "- Use CommonJS (require/module.exports). NO ES module syntax (import/export).\n"
                "- Every file must end with `module.exports = { ... }` exporting all public symbols.\n"
                "- Use async/await consistently, not raw .then() chains.\n"
                "- Handle errors with try/catch and re-throw or log via the project logger.\n"
                "- Do NOT use TypeScript syntax or type annotations.\n"
                "- Do NOT add import/export keywords at the top of files.\n"
                "- SQLite: use better-sqlite3 (synchronous API). No async DB calls.\n"
                "- When writing a new file, check EXISTING FILES above first -- require() from them.\n"
                "- Output ONLY the complete raw file content. No markdown fences, no commentary."
            )
        elif lang == "Python":
            return (
                "## OUTPUT RULES -- PYTHON\n"
                "- Use Python 3.9+ syntax. Type hints on public functions.\n"
                "- Imports: stdlib first, then third-party, then local (PEP 8).\n"
                "- Use f-strings, not .format() or %.\n"
                "- Do NOT add placeholder TODOs -- implement fully.\n"
                "- Output ONLY the complete raw file content. No markdown fences, no commentary."
            )
        else:
            return (
                "## OUTPUT RULES\n"
                "- Output ONLY the complete raw file content. No markdown fences, no commentary.\n"
                "- Implement fully -- no TODOs, no stubs."
            )

    # ------------------------------------------------------------------
    # File helpers
    # ------------------------------------------------------------------
    def _list_files(self) -> List[str]:
        result: List[str] = []
        for root, dirs, files in os.walk(self.workdir):
            dirs[:] = [
                d for d in dirs
                if d not in _SKIP_NAMES and not d.startswith(".")
            ]
            for f in sorted(files):
                ext = os.path.splitext(f)[1].lower()
                if ext in _SKIP_EXTS:
                    continue
                if f.startswith(".") and f not in (".env.example", ".eslintrc.js",
                                                    ".prettierrc", ".babelrc"):
                    continue
                result.append(os.path.join(root, f))
        return result

    def _read_rel(self, rel: str) -> Optional[str]:
        return self._read_abs(os.path.join(self.workdir, rel))

    @staticmethod
    def _read_abs(path: str) -> Optional[str]:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                return fh.read(_READ_LIMIT)
        except OSError:
            return None

    @staticmethod
    def _extract_json_keys(text: str, sections: tuple) -> List[str]:
        """Cheap key extraction from package.json without full parse."""
        keys: List[str] = []
        in_section = False
        for line in text.splitlines():
            stripped = line.strip()
            if any(f'"{s}"' in stripped for s in sections):
                in_section = True
            if in_section:
                m = re.match(r'"([\w@/-]+)"\s*:', stripped)
                if m:
                    keys.append(m.group(1))
                if stripped == "}," or stripped == "}":
                    in_section = False
        return keys

    @staticmethod
    def _extract_json_value(text: str, key: str) -> Optional[str]:
        m = re.search(rf'"{key}"\s*:\s*"([^"]+)"', text)
        return m.group(1) if m else None
