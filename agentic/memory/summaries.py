"""Summary helpers built on :class:`agentic.memory.database.Database`.

The MemoryAgent uses these to persist rolling repository and milestone
summaries. Keeping summaries in the DB lets later prompts include compact
context instead of re-reading the whole tree, while still exploiting the large
DeepSeek context window when needed.
"""
from __future__ import annotations

from typing import List, Optional

from .database import Database

REPO = "repo"
MILESTONE = "milestone"
DESIGN = "design"
REVIEW = "review"
PRIOR_ART = "prior_art"


def set_repo_summary(db: Database, content: str) -> None:
    db.add_summary(REPO, "repo", content)


def get_repo_summary(db: Database) -> Optional[str]:
    return db.latest_summary(REPO, "repo")


def set_milestone_summary(db: Database, milestone: str, content: str) -> None:
    db.add_summary(MILESTONE, milestone, content)


def get_milestone_summary(db: Database, milestone: str) -> Optional[str]:
    return db.latest_summary(MILESTONE, milestone)


def add_design_decision(db: Database, milestone: str, content: str) -> None:
    db.add_summary(DESIGN, milestone, content)


def add_review_note(db: Database, milestone: str, content: str) -> None:
    db.add_summary(REVIEW, milestone, content)


def add_prior_art(db: Database, milestone: str, content: str) -> None:
    """Store the ResearchAgent's digested existing-practice block."""
    db.add_summary(PRIOR_ART, milestone, content)


def context_block(db: Database, milestone: Optional[str] = None) -> str:
    """Assemble a compact context string from stored summaries for prompting."""
    parts: List[str] = []
    repo = get_repo_summary(db)
    if repo:
        parts.append(f"## Repository summary\n{repo}")
    if milestone:
        prior = db.latest_summary(PRIOR_ART, milestone)
        if prior:
            parts.append(
                "## Prior art — existing practice (reference, build on this; "
                f"do NOT re-derive)\n{prior}"
            )
        ms = get_milestone_summary(db, milestone)
        if ms:
            parts.append(f"## Milestone summary ({milestone})\n{ms}")
        design = db.latest_summary(DESIGN, milestone)
        if design:
            parts.append(f"## Design decisions ({milestone})\n{design}")
    return "\n\n".join(parts)
