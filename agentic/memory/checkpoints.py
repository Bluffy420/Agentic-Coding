"""Checkpoint helpers built on top of :class:`agentic.memory.database.Database`.

Checkpoints persist a JSON-serialisable snapshot of the LangGraph state so an
interrupted ``python main.py`` run can be resumed by the ResumeAgent.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from .database import Database

# Keys from the graph state that are safe and useful to persist. Large/transient
# fields (raw file contents, tool handles) are intentionally excluded.
_PERSISTED_KEYS = (
    "current_milestone",
    "phase",
    "plan_text",
    "roadmap",
    "chosen_strategy",
    "architecture",
    "repair_attempts",
    "repair_budget_bonus",
    "last_review",
    "last_test",
    "last_lint",
    "history",
    "completed_milestones",
)


def snapshot_state(state: Dict[str, Any]) -> Dict[str, Any]:
    """Pick the persistable subset of a graph state dict."""
    return {k: state.get(k) for k in _PERSISTED_KEYS if k in state}


def save(db: Database, state: Dict[str, Any], label: str = "auto") -> int:
    """Persist a checkpoint and return its id."""
    return db.save_checkpoint(label, snapshot_state(state))


def restore(db: Database) -> Optional[Dict[str, Any]]:
    """Return the most recent checkpoint state, or ``None`` if there is none."""
    cp = db.latest_checkpoint()
    return cp["state"] if cp else None
