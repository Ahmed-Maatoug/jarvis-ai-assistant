"""Chemistry projects — a bench you lay out before you commit to it.

Same shape as the workshop's project store, for the same reason: you work out
what a mix needs by arranging it and looking at it, not by writing a procedure
top to bottom in one go. A project is a free-form canvas of measured liquids
you can drag around, and only becomes a formulation — an ordered procedure with
safety checks — when you send it to the lab.

Placement is deliberately unconstrained. This is a thinking surface for working
out what a mix takes; snapping and ordering would add friction to the one thing
it is for. Order arrives later, when the lab turns it into steps.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .hazards import check_mixture, classify

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chem_projects (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    liquids    TEXT NOT NULL DEFAULT '[]',
    vessel     TEXT NOT NULL DEFAULT 'beaker',
    notes      TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chem_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChemProjectStore:
    def __init__(self, db_path: str | Path = "data/chem-projects.db") -> None:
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

    # ------------------------------------------------------------- projects

    def create(self, name: str, vessel: str = "beaker") -> dict[str, Any]:
        pid = uuid.uuid4().hex[:8]
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO chem_projects (id,name,liquids,vessel,created_at,updated_at)
                   VALUES (?,?,?,?,?,?)""",
                (pid, name.strip() or "Untitled mix", "[]", vessel, now, now),
            )
            conn.execute(
                "INSERT OR REPLACE INTO chem_state (key,value) VALUES ('current',?)", (pid,)
            )
            conn.commit()
        return {"id": pid, "name": name, "liquids": [], "vessel": vessel}

    def list(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id,name,vessel,liquids,updated_at FROM chem_projects"
                " ORDER BY updated_at DESC"
            ).fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "vessel": r["vessel"],
                "count": len(json.loads(r["liquids"] or "[]")),
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def get(self, pid: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM chem_projects WHERE id=?", (pid,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["liquids"] = json.loads(item.get("liquids") or "[]")
        return item

    def save(
        self,
        pid: str,
        name: str | None = None,
        liquids: list[dict] | None = None,
        vessel: str | None = None,
    ) -> str:
        current = self.get(pid)
        if not current:
            return f"no project {pid}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """UPDATE chem_projects
                   SET name=?, liquids=?, vessel=?, updated_at=? WHERE id=?""",
                (
                    (name if name is not None else current["name"]),
                    json.dumps(liquids if liquids is not None else current["liquids"]),
                    (vessel if vessel is not None else current["vessel"]),
                    _now(),
                    pid,
                ),
            )
            conn.commit()
        return "saved"

    def delete(self, pid: str) -> str:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM chem_projects WHERE id=?", (pid,))
            conn.commit()
        return "deleted" if cur.rowcount else f"no project {pid}"

    def duplicate(self, pid: str, name: str | None = None) -> dict[str, Any] | None:
        source = self.get(pid)
        if not source:
            return None
        clone = self.create(name or f"{source['name']} copy", source["vessel"])
        self.save(clone["id"], liquids=source["liquids"])
        return self.get(clone["id"])

    # ------------------------------------------------------------- current

    def current_id(self) -> str:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value FROM chem_state WHERE key='current'").fetchone()
        return row["value"] if row else ""

    def set_current(self, pid: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO chem_state (key,value) VALUES ('current',?)", (pid,)
            )
            conn.commit()

    def current(self) -> dict[str, Any]:
        """The open project, creating one if this is a first run."""
        pid = self.current_id()
        if pid and (project := self.get(pid)):
            return project
        existing = self.list()
        if existing:
            self.set_current(existing[0]["id"])
            return self.get(existing[0]["id"])  # type: ignore[return-value]
        created = self.create("Untitled mix")
        return self.get(created["id"])  # type: ignore[return-value]

    # ------------------------------------------------------------- liquids

    def add_liquid(
        self,
        name: str,
        amount: float,
        unit: str = "ml",
        hazard: str = "",
        x: float | None = None,
        y: float | None = None,
    ) -> dict[str, Any]:
        """Put a measured liquid on the canvas, or top up one already there."""
        project = self.current()
        liquids: list[dict] = list(project["liquids"])

        for entry in liquids:
            if entry["name"].lower() == name.lower():
                entry["amount"] = float(entry.get("amount", 0)) + amount
                self.save(project["id"], liquids=liquids)
                return self.get(project["id"])  # type: ignore[return-value]

        # New arrivals land in a loose grid rather than stacked at the origin.
        index = len(liquids)
        liquids.append(
            {
                "name": name,
                "amount": amount,
                "unit": unit,
                "hazard": (hazard or classify(name)).lower(),
                "x": x if x is not None else 60 + (index % 4) * 150,
                "y": y if y is not None else 60 + (index // 4) * 120,
            }
        )
        self.save(project["id"], liquids=liquids)
        return self.get(project["id"])  # type: ignore[return-value]

    def remove_liquid(self, name: str) -> str:
        project = self.current()
        liquids = [x for x in project["liquids"] if x["name"].lower() != name.lower()]
        if len(liquids) == len(project["liquids"]):
            return f"{name} is not on the canvas"
        self.save(project["id"], liquids=liquids)
        return f"removed {name}"

    def clear(self) -> str:
        project = self.current()
        self.save(project["id"], liquids=[])
        return f"cleared {project['name']}"

    def arrange(self) -> str:
        """Tidy the canvas into a neat grid."""
        project = self.current()
        liquids = list(project["liquids"])
        for index, entry in enumerate(liquids):
            entry["x"] = 60 + (index % 4) * 150
            entry["y"] = 60 + (index // 4) * 120
        self.save(project["id"], liquids=liquids)
        return f"arranged {len(liquids)} liquids"

    # ------------------------------------------------------------- safety

    def warnings(self, pid: str | None = None) -> list[str]:
        """Incompatibilities among whatever is currently on the canvas.

        Checked here as well as in the lab: a project is where things first get
        put side by side, and that is the moment to say so.
        """
        project = self.get(pid) if pid else self.current()
        if not project:
            return []
        return check_mixture(
            [(x["name"], x.get("hazard") or classify(x["name"])) for x in project["liquids"]]
        )
