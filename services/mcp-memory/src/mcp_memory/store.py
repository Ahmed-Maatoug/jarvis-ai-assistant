"""Durable key/value memory backed by SQLite.

Deliberately plain SQL and no ORM: this file is also read by jarvis-core at
session start to build the "what Jarvis already knows" preamble, so it needs to
stay trivially importable. Schema is Postgres-portable (see docs/MONETIZATION.md).
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    category   TEXT NOT NULL DEFAULT 'general',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_facts_category ON facts(category);

CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    backend    TEXT NOT NULL,
    session_id TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryStore:
    def __init__(self, db_path: str | Path = "data/memory.db") -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    # --- facts ---

    def remember(self, key: str, value: str, category: str = "general") -> str:
        key = key.strip().lower()
        if not key:
            return "error: empty key"
        now = _now()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT value FROM facts WHERE key = ?", (key,)).fetchone()
            if existing:
                conn.execute(
                    "UPDATE facts SET value = ?, category = ?, updated_at = ? WHERE key = ?",
                    (value, category, now, key),
                )
                conn.commit()
                return f"updated {key!r}: {existing[0]!r} -> {value!r}"
            conn.execute(
                "INSERT INTO facts (key, value, category, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (key, value, category, now, now),
            )
            conn.commit()
            return f"remembered {key!r} = {value!r}"

    def recall(self, key: str | None = None) -> dict[str, str]:
        with self._lock, self._connect() as conn:
            if key:
                row = conn.execute(
                    "SELECT key, value FROM facts WHERE key = ?", (key.strip().lower(),)
                ).fetchone()
                return {row[0]: row[1]} if row else {}
            rows = conn.execute("SELECT key, value FROM facts ORDER BY category, key").fetchall()
            return {k: v for k, v in rows}

    def search(self, term: str) -> dict[str, str]:
        like = f"%{term.strip().lower()}%"
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT key, value FROM facts WHERE key LIKE ? OR lower(value) LIKE ? ORDER BY key",
                (like, like),
            ).fetchall()
            return {k: v for k, v in rows}

    def forget(self, key: str) -> str:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM facts WHERE key = ?", (key.strip().lower(),))
            conn.commit()
            return f"forgot {key!r}" if cur.rowcount else f"no such fact: {key!r}"

    # --- backend session continuity (survives a core restart) ---

    def save_session(self, backend: str, session_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE backend = ?", (backend,))
            conn.execute(
                "INSERT INTO sessions (backend, session_id, updated_at) VALUES (?, ?, ?)",
                (backend, session_id, _now()),
            )
            conn.commit()

    def load_session(self, backend: str) -> str | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT session_id FROM sessions WHERE backend = ?", (backend,)
            ).fetchone()
            return row[0] if row else None
