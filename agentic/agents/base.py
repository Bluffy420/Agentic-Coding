"""Base class for all pipeline agents.

Each agent holds a reference to the shared :class:`AgentContext` and exposes a
single ``run(state)`` method that the LangGraph node wrappers call. Agents log
their activity to ``execution_history`` automatically via :meth:`record`.
"""
from __future__ import annotations

from typing import Any, Optional

from ..graph.state import AgentContext
from ..llm import chat, chat_json

# Terse-reasoning directive (a.k.a. "caveman reasoning"). Inspired by Chain of
# Draft (Xu et al., 2025): keeping internal reasoning to a few words per step
# matches full chain-of-thought accuracy on many tasks while using a fraction of
# the tokens — which on local hardware is a direct latency win. It is applied
# ONLY to judgement roles (see Config.terse_roles), never to roles that emit raw
# code or JSON (implementor, testwriter), where compressing the output would
# risk malformed results. The final line protects the structured output.
_TERSE_DIRECTIVE = (
    "## REASONING STYLE (token budget)\n"
    "Think in caveman shorthand: drop articles, pronouns and filler; use the "
    "fewest words that preserve the logic (aim 5 words per step, symbols/arrows "
    "fine, e.g. 'file missing add() -> fail'). Do NOT restate the prompt or "
    "narrate. This applies ONLY to your private reasoning — your FINAL answer "
    "(JSON, verdict, or file content) must still be complete, valid, and in the "
    "exact format the task below requires."
)


class BaseAgent:
    #: config role key used to resolve this agent's model
    role: str = "planner_model"
    #: short name used in logs
    name: str = "agent"

    def __init__(self, ctx: AgentContext):
        self.ctx = ctx
        self.cfg = ctx.config
        self.db = ctx.db

    # -- brief helpers --------------------------------------------------
    def brief_text(self) -> str:
        """Return the cached project brief injected into every prompt."""
        return self.ctx.brief.text()

    def brief_prefix(self, extra: str = "") -> str:
        """A standardised header block prepended to every system prompt.

        Combines the project brief with an optional per-agent extra note so
        every model call starts from the same rich, grounded context. When
        terse reasoning is enabled for this agent's role, the caveman-reasoning
        directive is prepended so the model spends fewer tokens thinking.
        """
        parts = ["# PROJECT CONTEXT (read carefully before acting)\n" + self.brief_text()]
        if self.cfg.terse_for(self.role):
            parts.insert(0, _TERSE_DIRECTIVE)
        if extra:
            parts.append(extra)
        return "\n\n".join(parts)

    # -- llm helpers ----------------------------------------------------
    def think(self, system: str, user: str, **overrides: Any) -> str:
        """Plain text completion using this agent's configured model."""
        return chat(self.role, system, user, config=self.cfg, **overrides)

    def think_json(self, system: str, user: str, default: Any = None, **overrides: Any) -> Any:
        """JSON completion using this agent's configured model."""
        return chat_json(self.role, system, user, config=self.cfg, default=default, **overrides)

    # -- logging --------------------------------------------------------
    def record(self, status: str, milestone: str = "", detail: str = "") -> None:
        self.db.log_execution(self.name, status, milestone=milestone, detail=detail)

    def remember(self, key: str, value: Any) -> None:
        self.db.remember(self.name, key, value)

    # -- interface ------------------------------------------------------
    def run(self, state: dict) -> dict:  # pragma: no cover - overridden
        raise NotImplementedError
