"""Append-only SQLite audit log. Never truncated. One row per interesting event."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis_shared import AuditEntry


_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    session_id TEXT NOT NULL,
    turn_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    cost_usd REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_audit_session ON audit(session_id);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts);
CREATE INDEX IF NOT EXISTS idx_audit_kind ON audit(kind);
"""


class AuditLog:
    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def write(self, entry: AuditEntry) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO audit (ts, session_id, turn_id, kind, payload, cost_usd) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    entry.ts.isoformat(),
                    entry.session_id,
                    entry.turn_id,
                    entry.kind,
                    json.dumps(entry.payload, default=str),
                    entry.cost_usd,
                ),
            )
            conn.commit()

    def daily_spend(self, day: datetime | None = None) -> float:
        day = day or datetime.utcnow()
        prefix = day.date().isoformat()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(cost_usd), 0) FROM audit WHERE ts LIKE ?", (f"{prefix}%",)
            ).fetchone()
            return float(row[0] or 0.0)

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]
