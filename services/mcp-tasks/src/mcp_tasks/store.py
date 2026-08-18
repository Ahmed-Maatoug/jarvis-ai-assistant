"""Task records, shared between the MCP server and jarvis-core.

The server writes; core polls for finished work so it can announce it. SQLite
rather than an in-process queue precisely because two processes need to see the
same state, and because a task should survive core restarting mid-run.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT NOT NULL,
    status      TEXT NOT NULL,          -- queued | running | done | failed | cancelled
    result      TEXT,
    error       TEXT,
    announced   INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TaskStore:
    def __init__(self, db_path: str | Path = "data/tasks.db") -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.row_factory = sqlite3.Row
        return conn

    def create(self, task_id: str, title: str, description: str) -> None:
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO tasks (id,title,description,status,created_at,updated_at)"
                " VALUES (?,?,?,'queued',?,?)",
                (task_id, title, description, now, now),
            )
            conn.commit()

    def set_status(
        self, task_id: str, status: str, result: str | None = None, error: str | None = None
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET status=?, result=COALESCE(?,result),"
                " error=COALESCE(?,error), updated_at=? WHERE id=?",
                (status, result, error, _now(), task_id),
            )
            conn.commit()

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            return dict(row) if row else None

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id,title,status,created_at,updated_at FROM tasks"
                " ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def take_unannounced(self) -> list[dict[str, Any]]:
        """Finished tasks core hasn't told the user about yet.

        Marked as announced in the same transaction as the read, so a restart
        mid-announcement can't produce the same spoken update twice.
        """
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tasks WHERE announced=0 AND status IN ('done','failed')"
            ).fetchall()
            if rows:
                conn.executemany(
                    "UPDATE tasks SET announced=1 WHERE id=?", [(r["id"],) for r in rows]
                )
                conn.commit()
            return [dict(r) for r in rows]
