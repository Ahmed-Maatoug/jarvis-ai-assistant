"""Build projects — the things you're making, and what goes into them.

Stored so both the canvas and Jarvis operate on exactly the same object: drag a
part in and he can reason about it; ask him to add one and it appears under your
cursor. One store, two hands.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    parts      TEXT NOT NULL DEFAULT '[]',
    notes      TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProjectStore:
    def __init__(self, db_path: str | Path = "data/projects.db") -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    # --- projects ---

    def create(self, name: str, parts: list[dict] | None = None) -> dict[str, Any]:
        pid = uuid.uuid4().hex[:8]
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO projects (id,name,parts,created_at,updated_at) VALUES (?,?,?,?,?)",
                (pid, name.strip() or "Untitled build", json.dumps(parts or []), now, now),
            )
            conn.execute(
                "INSERT OR REPLACE INTO state (key,value) VALUES ('current',?)", (pid,)
            )
            conn.commit()
        return {"id": pid, "name": name, "parts": parts or []}

    def list(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id,name,parts,updated_at FROM projects ORDER BY updated_at DESC"
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["part_count"] = len(json.loads(d.pop("parts") or "[]"))
                out.append(d)
            return out

    def get(self, pid: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["parts"] = json.loads(d["parts"] or "[]")
            return d

    def save(self, pid: str, name: str | None = None, parts: list[dict] | None = None) -> str:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM projects WHERE id=?", (pid,)).fetchone()
            if not row:
                return "no such project"
            if name is not None:
                conn.execute("UPDATE projects SET name=?, updated_at=? WHERE id=?", (name, _now(), pid))
            if parts is not None:
                conn.execute(
                    "UPDATE projects SET parts=?, updated_at=? WHERE id=?",
                    (json.dumps(parts), _now(), pid),
                )
            conn.commit()
            return "saved"

    def rename(self, pid: str, name: str) -> str:
        return "renamed" if self.save(pid, name=name) == "saved" else "no such project"

    def delete(self, pid: str) -> str:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id=?", (pid,))
            conn.commit()
            if not cur.rowcount:
                return "no such project"
        # Deleting the open project would otherwise leave a dangling pointer.
        if self.current_id() == pid:
            remaining = self.list()
            self.set_current(remaining[0]["id"] if remaining else "")
        return "deleted"

    def duplicate(self, pid: str, name: str | None = None) -> dict[str, Any] | None:
        src = self.get(pid)
        if not src:
            return None
        return self.create(name or f"{src['name']} copy", src["parts"])

    # --- which project is open ---

    def current_id(self) -> str:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value FROM state WHERE key='current'").fetchone()
            return row["value"] if row else ""

    def set_current(self, pid: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO state (key,value) VALUES ('current',?)", (pid,))
            conn.commit()

    def current(self) -> dict[str, Any]:
        """The open project, creating a first one if none exists."""
        pid = self.current_id()
        if pid and (proj := self.get(pid)):
            return proj
        existing = self.list()
        if existing:
            self.set_current(existing[0]["id"])
            return self.get(existing[0]["id"]) or {}
        return self.create("Untitled build")

    # --- parts within the open project ---

    def add_part(self, name: str, qty: float, unit: str = "pcs") -> str:
        proj = self.current()
        parts = proj.get("parts", [])
        # Placed in a loose grid so voice-added parts don't stack on one spot.
        index = len(parts)
        parts.append(
            {
                "uid": uuid.uuid4().hex[:7],
                "name": name,
                "qty": qty,
                "unit": unit,
                "x": 60 + (index % 5) * 150,
                "y": 60 + (index // 5) * 110,
            }
        )
        self.save(proj["id"], parts=parts)
        return f"added {qty} {unit} of {name} to {proj['name']}"

    def remove_part(self, name: str) -> str:
        proj = self.current()
        parts = proj.get("parts", [])
        keep = [p for p in parts if p.get("name", "").lower() != name.strip().lower()]
        if len(keep) == len(parts):
            return f"{name!r} is not in this build"
        self.save(proj["id"], parts=keep)
        return f"removed {name} from {proj['name']}"

    def clear_parts(self) -> str:
        proj = self.current()
        self.save(proj["id"], parts=[])
        return f"cleared {proj['name']}"

    def arrange(self) -> str:
        """Lay the parts out in a tidy grid, heaviest items first."""
        proj = self.current()
        parts = sorted(proj.get("parts", []), key=lambda p: -float(p.get("qty", 0)))
        for i, p in enumerate(parts):
            p["x"] = 60 + (i % 5) * 150
            p["y"] = 60 + (i // 5) * 110
        self.save(proj["id"], parts=parts)
        return f"arranged {len(parts)} parts in {proj['name']}"
