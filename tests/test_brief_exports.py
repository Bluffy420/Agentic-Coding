"""Regression tests for ProjectBrief export extraction.

The export list in the project brief is the single most important grounding
signal injected into every agent prompt: it tells the implementor which
functions each existing module actually provides. When extraction silently
returns ``""`` for a heavily-required module (e.g. a ``module.exports = {...}``
object of method shorthands, or ``module.exports = SomeClass``), downstream
agents hallucinate APIs that do not exist. These tests pin the shapes that
previously slipped through.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agentic.brief import ProjectBrief  # noqa: E402


def ex(content: str, rel: str = "mod.js") -> list:
    return [s.strip() for s in ProjectBrief._extract_exports(rel, content).split(",") if s.strip()]


def test_classic_property_object():
    src = "module.exports = {\n  paths: {a:1},\n  ollama: {b:2},\n};"
    assert ex(src) == ["paths", "ollama"]


def test_shorthand_property_object():
    src = "function generate(){}\nmodule.exports = { generate, toSlug, countWords };"
    assert ex(src) == ["generate", "toSlug", "countWords"]


def test_method_shorthand_object():
    # The db.js shape: a const object literal of method shorthands, re-exported.
    src = (
        "const db = {\n"
        "  get instance() { return 1; },\n"
        "  upsertKeyword(topicId, keyword) { return nested({x:1}); },\n"
        "  getKeywords(status = null) { return []; },\n"
        "};\n"
        "module.exports = db;"
    )
    got = ex(src)
    assert "upsertKeyword" in got and "getKeywords" in got and "instance" in got
    # Names nested inside method bodies must NOT leak out.
    assert "nested" not in got and "x" not in got


def test_export_class_methods():
    src = (
        "class KeywordPipeline {\n"
        "  constructor() {}\n"
        "  async run(topic) {}\n"
        "  filterKeywords(kw) {}\n"
        "}\n"
        "module.exports = { KeywordPipeline };"
    )
    got = ex(src)
    assert "KeywordPipeline" in got


def test_dotted_exports():
    src = "exports.foo = 1;\nmodule.exports.bar = 2;"
    assert set(ex(src)) == {"foo", "bar"}


def test_constructor_filtered_out():
    src = "class X { constructor(){} doThing(){} }\nmodule.exports = X;"
    got = ex(src)
    assert "doThing" in got and "constructor" not in got


def test_python_defs_and_classes():
    src = "def alpha():\n    pass\n\nclass Beta:\n    pass\n"
    assert ex(src, rel="mod.py") == ["alpha", "Beta"]


def test_empty_content_returns_empty():
    assert ProjectBrief._extract_exports("mod.js", "") == ""
