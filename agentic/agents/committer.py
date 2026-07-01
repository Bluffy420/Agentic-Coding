"""CommitAgent.

Once a milestone passes review/tests/lint, generates a conventional commit
message describing the work and commits it (if the workdir is a git repo).
Records the commit in the database. Auto-commit can be disabled via config.
"""
from __future__ import annotations

from .base import BaseAgent

COMMIT_SYSTEM = """You are CommitAgent. Write a single Conventional Commits
message for the completed milestone. Format:

<type>(<scope>): <short summary>

<body: 1-3 bullet points of what changed>

Use type feat/fix/refactor/test/chore as appropriate. Output ONLY the commit
message text, nothing else."""


class CommitAgent(BaseAgent):
    role = "committer_model"
    name = "committer"

    def run(self, state: dict) -> dict:
        milestone = state.get("current_milestone", "")
        artifacts = self.db.artifacts_for(milestone)
        file_list = "\n".join(f"- {a['action']}: {a['path']}" for a in artifacts) or "- (no tracked files)"

        if not self.cfg.auto_commit or not self.ctx.git.is_repo():
            state["phase"] = "commit:skipped"
            self.record("skipped", milestone=milestone,
                        detail="auto_commit off or not a git repo")
            state.setdefault("history", []).append(
                f"Committer skipped for '{milestone}' (no git / disabled)."
            )
            return state

        message = self.think(
            COMMIT_SYSTEM,
            f"Milestone: {milestone}\n"
            f"Description: {state.get('milestone_description','')}\n"
            f"Files changed:\n{file_list}\n",
        ).strip()
        if not message:
            message = f"feat({milestone}): implement {milestone}"

        sha = self.ctx.git.commit(message)
        if sha:
            self.db.record_commit(milestone, sha, message)
            self.record("committed", milestone=milestone, detail=f"{sha} {message[:200]}")
            state.setdefault("history", []).append(
                f"Committer committed '{milestone}' as {sha}."
            )
        else:
            self.record("nochange", milestone=milestone, detail="nothing to commit")
            state.setdefault("history", []).append(
                f"Committer: nothing to commit for '{milestone}'."
            )
        state["phase"] = "commit"
        return state
