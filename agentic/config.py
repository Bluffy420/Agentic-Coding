"""Configuration loading for the agentic pipeline.

Reads ``config/config.yaml`` and exposes a small typed-ish accessor so the rest
of the codebase never has to know where the file lives or how it is shaped.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Dict

import yaml

# Repository root = two levels up from this file (agentic/config.py -> repo).
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG_PATH = os.path.join(REPO_ROOT, "config", "config.yaml")


class Config:
    """Thin wrapper around the parsed YAML with convenience accessors."""

    def __init__(self, data: Dict[str, Any], path: str):
        self._data = data
        self.path = path

    # -- raw access -------------------------------------------------------
    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    # -- ollama -----------------------------------------------------------
    @property
    def ollama(self) -> Dict[str, Any]:
        return self._data.get("ollama", {})

    @property
    def base_url(self) -> str:
        return self.ollama.get("base_url", "http://localhost:11434")

    @property
    def num_ctx(self) -> int:
        return int(self.ollama.get("num_ctx", 128000))

    @property
    def request_timeout(self) -> int:
        return int(self.ollama.get("request_timeout", 600))

    @property
    def temperature(self) -> float:
        return float(self.ollama.get("temperature", 0.2))

    @property
    def keep_alive(self) -> str:
        """How long Ollama keeps the model resident between calls.

        On a small (6 GB) GPU the dominant cost is reloading weights when a
        different model is requested. Keeping a single model alive for the
        whole run avoids that swap thrash. Accepts Ollama duration strings
        (e.g. ``"30m"``, ``"1h"``) or ``-1`` to keep it loaded indefinitely.
        """
        return str(self.ollama.get("keep_alive", "10m"))

    @property
    def num_predict(self) -> int:
        """Cap on generated tokens per call (-1 = unbounded).

        Bounds runaway generations that would otherwise blow the small KV
        cache and stall a 6 GB card.
        """
        return int(self.ollama.get("num_predict", -1))

    @property
    def brief_char_budget(self) -> int:
        """Soft char budget for the ProjectBrief injected into every prompt.

        ``0`` = unbounded (full inventory). On a small context window (6 GB
        profile) this trims the file inventory so it doesn't crowd out the task.
        """
        return int(self.ollama.get("brief_char_budget", 0))

    @property
    def cloud_max_retries(self) -> int:
        """Retries for cloud-provider calls (e.g. Mistral) on 429/5xx.

        Free-tier cloud keys hit rate limits readily; the SDK backs off and
        retries this many times before giving up.
        """
        return int(self.ollama.get("cloud_max_retries", 4))

    # -- reasoning style --------------------------------------------------
    # Roles that emit raw code/JSON as their PRIMARY output — terse reasoning is
    # never auto-applied here because compressing their output risks malformed
    # files. (Reviewer/judge/etc. reason then emit small JSON, so they're safe.)
    _TERSE_UNSAFE_ROLES = ("implementor_model", "testwriter_model")

    @property
    def terse_reasoning(self) -> Any:
        """Config switch for caveman/terse internal reasoning.

        Accepts: ``true``/``false`` (all judgement roles / none), or a list of
        role keys to enable. Defaults to ``false`` (off) so behaviour is
        unchanged unless a profile opts in.
        """
        return self.ollama.get("terse_reasoning", False)

    def terse_for(self, role: str) -> bool:
        """Whether the terse-reasoning directive applies to ``role``."""
        long = role if role.endswith("_model") else f"{role}_model"
        if long in self._TERSE_UNSAFE_ROLES:
            return False
        setting = self.terse_reasoning
        if isinstance(setting, (list, tuple)):
            return long in setting or role in setting
        return bool(setting)

    # -- web research -----------------------------------------------------
    @property
    def research(self) -> Dict[str, Any]:
        return self._data.get("research", {})

    @property
    def research_enabled(self) -> bool:
        """Off by default — offline runs are unaffected unless a profile opts in."""
        return bool(self.research.get("enabled", False))

    @property
    def research_max_results(self) -> int:
        return int(self.research.get("max_results", 4))

    @property
    def research_fetch(self) -> int:
        """How many top results to actually fetch + digest."""
        return int(self.research.get("fetch", 2))

    @property
    def research_fetch_chars(self) -> int:
        return int(self.research.get("fetch_chars", 6000))

    @property
    def research_digest_chars(self) -> int:
        """Cap on the combined web text handed to the digest model."""
        return int(self.research.get("digest_chars", 10000))

    @property
    def research_timeout(self) -> int:
        return int(self.research.get("timeout", 15))

    # -- models -----------------------------------------------------------
    @property
    def models(self) -> Dict[str, str]:
        return self._data.get("models", {})

    def model_for(self, role: str) -> str:
        """Resolve the model name for a role key (e.g. ``planner_model``)."""
        models = self.models
        if role in models:
            return models[role]
        # Allow callers to pass the short role ("planner") too.
        long = role if role.endswith("_model") else f"{role}_model"
        return models.get(long, models.get("planner_model", "deepseek-r1:latest"))

    def options_for(self, role: str) -> Dict[str, Any]:
        long = role if role.endswith("_model") else f"{role}_model"
        return self._data.get("model_options", {}).get(long, {})

    # -- execution --------------------------------------------------------
    @property
    def execution(self) -> Dict[str, Any]:
        return self._data.get("execution", {})

    @property
    def max_repair_attempts(self) -> int:
        return int(self.execution.get("max_repair_attempts", 4))

    @property
    def max_block_retries(self) -> int:
        """Times a blocked milestone is re-attempted before being left blocked."""
        return int(self.execution.get("max_block_retries", 2))

    @property
    def interactive_gate(self) -> bool:
        """Pause for operator input when a milestone exhausts its repair budget.

        When ``True`` (default) and a terminal is attached, the pipeline offers
        continue/retry/skip/ignore-tests/stop instead of silently blocking.
        Set ``False`` for unattended/CI runs to keep the original headless
        behaviour.
        """
        return bool(self.execution.get("interactive_gate", True))

    @property
    def assume_tty(self) -> bool:
        """Skip the child process's own ``sys.stdin.isatty()`` check.

        Set by ``kiro`` (via ``--interactive``) when *it* has already
        confirmed its own stdin is a real terminal, since stdio inheritance
        through a subprocess is unreliable on Windows and can report
        ``isatty() == False`` for the child even when a human is plainly
        sitting at the prompt. Without this, the escalation gate would
        silently fall back to blocking instead of prompting.
        """
        return bool(self.execution.get("assume_tty", False))

    @property
    def gate_retry_bonus(self) -> int:
        """Extra repair attempts granted when the operator picks 'retry' at the gate."""
        return int(self.execution.get("gate_retry_bonus", 5))

    @property
    def auto_skip_on_test_exhaust(self) -> bool:
        """Auto-skip (don't block, don't prompt) a milestone that exhausts its
        repair budget on test/lint failures — in BOTH headless and
        interactive runs.

        Useful for projects where some milestones genuinely can't be tested
        locally (they need live API keys, external services, etc.): rather
        than looping through the full repair budget and then blocking (or
        prompting an attached operator to press "skip" by hand) every time,
        the milestone is marked ``skipped`` and the planner moves straight
        on to the next one. Same end state as the operator's manual "skip"
        choice at the gate.

        Does not affect the reviewer's own repair-budget exhaustion —
        structural review failures still prompt interactively (or block
        headlessly) by default, since those usually mean the implementation
        itself is broken rather than "untestable".
        """
        return bool(self.execution.get("auto_skip_on_test_exhaust", True))

    @property
    def max_milestones_per_run(self) -> int:
        return int(self.execution.get("max_milestones_per_run", 0))

    @property
    def graph_recursion_limit(self) -> int:
        return int(self.execution.get("graph_recursion_limit", 200))

    @property
    def run_linters(self) -> bool:
        return bool(self.execution.get("run_linters", True))

    @property
    def run_tests(self) -> bool:
        return bool(self.execution.get("run_tests", True))

    @property
    def auto_commit(self) -> bool:
        return bool(self.execution.get("auto_commit", True))

    # -- paths ------------------------------------------------------------
    @property
    def paths(self) -> Dict[str, Any]:
        return self._data.get("paths", {})

    def plan_path(self, workdir: str) -> str:
        return os.path.join(workdir, self.paths.get("plan_file", "PROJECT_PLAN.md"))

    def database_path(self, workdir: str) -> str:
        db = self.paths.get("database", "storage/memory.db")
        if os.path.isabs(db):
            return db
        return os.path.join(workdir, db)

    @property
    def protected(self) -> list:
        return list(self.paths.get("protected", [".git", ".venv"]))


@lru_cache(maxsize=4)
def load_config(path: str | None = None) -> Config:
    """Load and cache the configuration."""
    cfg_path = path or os.environ.get("AGENTIC_CONFIG", DEFAULT_CONFIG_PATH)
    with open(cfg_path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return Config(data, cfg_path)
