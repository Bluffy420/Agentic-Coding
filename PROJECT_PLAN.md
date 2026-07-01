# PROJECT_PLAN.md

> This is the input the Agentic Pipeline reads. Replace it with your own
> project's plan. The PlannerAgent ingests this entire file (DeepSeek-R1's 128k
> context window handles very large plans) and decomposes it into milestones.

## Project: String Utilities Library

Build a small, well-tested Python utility library named `strutils` providing
common string helpers. It must be pure-Python, dependency-free, and fully
covered by pytest.

## Requirements

### Milestone: core_module
Create `strutils/__init__.py` and `strutils/core.py`.
`core.py` must provide:
- `slugify(text: str) -> str` — lowercase, spaces and runs of non-alphanumeric
  characters collapsed to single hyphens, leading/trailing hyphens stripped.
- `truncate(text: str, length: int, suffix: str = "...") -> str` — return text
  unchanged if within `length`, otherwise cut to `length` characters including
  the suffix.
- `word_count(text: str) -> int` — number of whitespace-separated words.
Acceptance: the module imports cleanly and all three functions exist with the
described behaviour.

### Milestone: tests
Create `tests/test_core.py` with pytest tests covering `slugify`, `truncate`
and `word_count`, including edge cases (empty string, already-short text,
multiple spaces, punctuation).
Acceptance: `pytest` passes with multiple test cases.

### Milestone: packaging
Add a `pyproject.toml` declaring the `strutils` package (name, version 0.1.0,
Python >=3.9) and a short `README.md` for the library documenting each function
with a usage example.
Acceptance: `pyproject.toml` is valid TOML and README documents all functions.
