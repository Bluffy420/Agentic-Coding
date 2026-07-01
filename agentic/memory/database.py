"""SQLite-backed persistent memory for the agentic pipeline.

A single :class:`Database` object owns the connection and exposes typed helper
methods for every table. All pipeline state that must survive a process restart
lives here: tasks, milestones, agent memory, execution history, summaries,
artifacts, commits and checkpoints.

The connection uses WAL mode and ``check_same_thread=False`` so it is safe to
share across the LangGraph nodes that run in the same process.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS milestones (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    description     TEXT,
    priority        INTEGER DEFAULT 0,
    dependencies    TEXT,                 -- JSON array of milestone names
    status          TEXT DEFAULT 'pending', -- pending|in_progress|complete|blocked|skipped
    acceptance      TEXT,                 -- acceptance criteria text
    created_at      REAL,
    updated_at      REAL,
    UNIQUE(name)
);

CREATE TABLE IF NOT EXISTS tasks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    milestone_id    INTEGER,
    title           TEXT NOT NULL,
    description     TEXT,
    status          TEXT DEFAULT 'pending', -- pending|in_progress|done|failed
    retry_count     INTEGER DEFAULT 0,
    result          TEXT,
    created_at      REAL,
    updated_at      REAL,
    FOREIGN KEY (milestone_id) REFERENCES milestones(id)
);

CREATE TABLE IF NOT EXISTS agent_memory (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    agent           TEXT NOT NULL,
    key             TEXT,
    value           TEXT,                 -- JSON or text
    created_at      REAL
);

CREATE TABLE IF NOT EXISTS execution_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    node            TEXT NOT NULL,
    milestone       TEXT,
    status          TEXT,
    detail          TEXT,
    created_at      REAL
);

CREATE TABLE IF NOT EXISTS summaries (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    scope           TEXT,                 -- repo|milestone|design|review
    ref             TEXT,                 -- e.g. milestone name
    content         TEXT,
    created_at      REAL
);

CREATE TABLE IF NOT EXISTS artifacts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    milestone       TEXT,
    path            TEXT NOT NULL,
    action          TEXT,                 -- created|modified|deleted
    created_at      REAL
);

CREATE TABLE IF NOT EXISTS commits (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    milestone       TEXT,
    sha             TEXT,
    message         TEXT,
    created_at      REAL
);

CREATE TABLE IF NOT EXISTS checkpoints (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    label           TEXT,
    state           TEXT,                 -- JSON blob of the graph state
    created_at      REAL
);

CREATE TABLE IF NOT EXISTS kv (
    key             TEXT PRIMARY KEY,
    value           TEXT,
    updated_at      REAL
);
"""


def _now() -> float:
    return time.time()


class Database:
    """Owns the SQLite connection and provides per-table helpers."""

    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.commit()
            self.conn.close()
        except sqlite3.Error:
            pass

    # ------------------------------------------------------------------ #
    # milestones
    # ------------------------------------------------------------------ #
    def upsert_milestone(
        self,
        name: str,
        description: str = "",
        priority: int = 0,
        dependencies: Optional[List[str]] = None,
        acceptance: str = "",
        status: str = "pending",
    ) -> int:
        deps = json.dumps(dependencies or [])
        now = _now()
        cur = self.conn.execute(
            """INSERT INTO milestones (name, description, priority, dependencies,
                   acceptance, status, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(name) DO UPDATE SET
                   description=excluded.description,
                   priority=excluded.priority,
                   dependencies=excluded.dependencies,
                   acceptance=excluded.acceptance,
                   updated_at=excluded.updated_at""",
            (name, description, priority, deps, acceptance, status, now, now),
        )
        self.conn.commit()
        if cur.lastrowid:
            row = self.conn.execute(
                "SELECT id FROM milestones WHERE name=?", (name,)
            ).fetchone()
            return row["id"]
        return cur.lastrowid

    def set_milestone_status(self, name: str, status: str) -> None:
        self.conn.execute(
            "UPDATE milestones SET status=?, updated_at=? WHERE name=?",
            (status, _now(), name),
        )
        self.conn.commit()

    def get_milestone(self, name: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM milestones WHERE name=?", (name,)
        ).fetchone()
        return self._row_to_milestone(row) if row else None

    def all_milestones(self) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM milestones ORDER BY priority ASC, id ASC"
        ).fetchall()
        return [self._row_to_milestone(r) for r in rows]

    def next_pending_milestone(self) -> Optional[Dict[str, Any]]:
        """Return the highest-priority milestone whose dependencies are met."""
        done = {
            m["name"]
            for m in self.all_milestones()
            if m["status"] == "complete"
        }
        for m in self.all_milestones():
            if m["status"] in ("complete", "blocked", "skipped"):
                continue
            if all(dep in done for dep in m["dependencies"]):
                return m
        return None

    def block_retry_count(self, name: str) -> int:
        """How many times this milestone has been reset out of ``blocked``."""
        return int(self.kv_get(f"block_retries:{name}", 0) or 0)

    def reset_blocked_for_retry(self, max_retries: int) -> List[str]:
        """Reset blocked milestones back to ``pending`` for another attempt.

        A milestone is only reset while its recorded block-retry count is below
        ``max_retries``; each reset increments that count. This prevents a
        single bad LLM pass from permanently abandoning a milestone (and any
        milestones that depend on it) while still bounding the loop.

        Returns the names that were reset (empty if none are retriable).
        """
        if max_retries <= 0:
            return []
        reset: List[str] = []
        for m in self.all_milestones():
            if m["status"] != "blocked":
                continue
            name = m["name"]
            if self.block_retry_count(name) >= max_retries:
                continue
            self.kv_set(f"block_retries:{name}", self.block_retry_count(name) + 1)
            self.set_milestone_status(name, "pending")
            reset.append(name)
        return reset

    @staticmethod
    def _row_to_milestone(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        try:
            d["dependencies"] = json.loads(d.get("dependencies") or "[]")
        except (json.JSONDecodeError, TypeError):
            d["dependencies"] = []
        return d

    # ------------------------------------------------------------------ #
    # tasks
    # ------------------------------------------------------------------ #
    def add_task(
        self, milestone_id: Optional[int], title: str, description: str = ""
    ) -> int:
        now = _now()
        cur = self.conn.execute(
            """INSERT INTO tasks (milestone_id, title, description, created_at, updated_at)
               VALUES (?,?,?,?,?)""",
            (milestone_id, title, description, now, now),
        )
        self.conn.commit()
        return cur.lastrowid

    def update_task(
        self,
        task_id: int,
        status: Optional[str] = None,
        result: Optional[str] = None,
        bump_retry: bool = False,
    ) -> None:
        sets, params = [], []
        if status is not None:
            sets.append("status=?")
            params.append(status)
        if result is not None:
            sets.append("result=?")
            params.append(result)
        if bump_retry:
            sets.append("retry_count = retry_count + 1")
        sets.append("updated_at=?")
        params.append(_now())
        params.append(task_id)
        self.conn.execute(
            f"UPDATE tasks SET {', '.join(sets)} WHERE id=?", params
        )
        self.conn.commit()

    def tasks_for_milestone(self, milestone_id: int) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM tasks WHERE milestone_id=? ORDER BY id ASC",
            (milestone_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ #
    # agent_memory
    # ------------------------------------------------------------------ #
    def remember(self, agent: str, key: str, value: Any) -> None:
        val = value if isinstance(value, str) else json.dumps(value)
        self.conn.execute(
            "INSERT INTO agent_memory (agent, key, value, created_at) VALUES (?,?,?,?)",
            (agent, key, val, _now()),
        )
        self.conn.commit()

    def recall(self, agent: str, key: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        if key is not None:
            rows = self.conn.execute(
                "SELECT * FROM agent_memory WHERE agent=? AND key=? ORDER BY id DESC LIMIT ?",
                (agent, key, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM agent_memory WHERE agent=? ORDER BY id DESC LIMIT ?",
                (agent, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ #
    # execution_history
    # ------------------------------------------------------------------ #
    def log_execution(
        self, node: str, status: str, milestone: str = "", detail: str = ""
    ) -> None:
        self.conn.execute(
            """INSERT INTO execution_history (node, milestone, status, detail, created_at)
               VALUES (?,?,?,?,?)""",
            (node, milestone, status, detail[:8000], _now()),
        )
        self.conn.commit()

    def recent_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM execution_history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ #
    # summaries
    # ------------------------------------------------------------------ #
    def add_summary(self, scope: str, ref: str, content: str) -> None:
        self.conn.execute(
            "INSERT INTO summaries (scope, ref, content, created_at) VALUES (?,?,?,?)",
            (scope, ref, content, _now()),
        )
        self.conn.commit()

    def latest_summary(self, scope: str, ref: Optional[str] = None) -> Optional[str]:
        if ref is not None:
            row = self.conn.execute(
                "SELECT content FROM summaries WHERE scope=? AND ref=? ORDER BY id DESC LIMIT 1",
                (scope, ref),
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT content FROM summaries WHERE scope=? ORDER BY id DESC LIMIT 1",
                (scope,),
            ).fetchone()
        return row["content"] if row else None

    # ------------------------------------------------------------------ #
    # artifacts
    # ------------------------------------------------------------------ #
    def record_artifact(self, milestone: str, path: str, action: str) -> None:
        self.conn.execute(
            "INSERT INTO artifacts (milestone, path, action, created_at) VALUES (?,?,?,?)",
            (milestone, path, action, _now()),
        )
        self.conn.commit()

    def artifacts_for(self, milestone: str) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM artifacts WHERE milestone=? ORDER BY id ASC", (milestone,)
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ #
    # commits
    # ------------------------------------------------------------------ #
    def record_commit(self, milestone: str, sha: str, message: str) -> None:
        self.conn.execute(
            "INSERT INTO commits (milestone, sha, message, created_at) VALUES (?,?,?,?)",
            (milestone, sha, message, _now()),
        )
        self.conn.commit()

    # ------------------------------------------------------------------ #
    # checkpoints
    # ------------------------------------------------------------------ #
    def save_checkpoint(self, label: str, state: Dict[str, Any]) -> int:
        cur = self.conn.execute(
            "INSERT INTO checkpoints (label, state, created_at) VALUES (?,?,?)",
            (label, json.dumps(state, default=str), _now()),
        )
        self.conn.commit()
        return cur.lastrowid

    def latest_checkpoint(self) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM checkpoints ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["state"] = json.loads(d["state"])
        except (json.JSONDecodeError, TypeError):
            d["state"] = {}
        return d

    # ------------------------------------------------------------------ #
    # kv (simple persisted scalars, e.g. plan hash)
    # ------------------------------------------------------------------ #
    def kv_set(self, key: str, value: Any) -> None:
        val = value if isinstance(value, str) else json.dumps(value)
        self.conn.execute(
            """INSERT INTO kv (key, value, updated_at) VALUES (?,?,?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
            (key, val, _now()),
        )
        self.conn.commit()

    def kv_get(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default
