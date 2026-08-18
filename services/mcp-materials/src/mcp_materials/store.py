"""Inventory of what you have to build with.

Quantities are REAL numbers, not integers: you have 2.5 metres of wire, not 2 or
3. Stock movements are recorded rather than just overwritten, so "how much
solder did that project actually use" stays answerable later.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS materials (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    quantity   REAL NOT NULL DEFAULT 0,
    unit       TEXT NOT NULL DEFAULT 'pcs',
    category   TEXT NOT NULL DEFAULT 'general',
    location   TEXT,
    notes      TEXT,
    unit_price REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mat_category ON materials(category);

CREATE TABLE IF NOT EXISTS movements (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    delta     REAL NOT NULL,
    reason    TEXT,
    ts        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mov_name ON movements(name);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MaterialStore:
    def __init__(self, db_path: str | Path = "data/materials.db") -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            # Older databases predate pricing; add the column in place.
            cols = {r[1] for r in conn.execute('PRAGMA table_info(materials)')}
            if 'unit_price' not in cols:
                conn.execute('ALTER TABLE materials ADD COLUMN unit_price REAL NOT NULL DEFAULT 0')
                conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def add(
        self,
        name: str,
        quantity: float = 0,
        unit: str = "pcs",
        category: str = "general",
        location: str | None = None,
        notes: str | None = None,
        unit_price: float | None = None,
    ) -> str:
        name = name.strip()
        if not name:
            return "error: a material needs a name"
        now = _now()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT quantity FROM materials WHERE name = ?", (name,)).fetchone()
            if row:
                # Adding a material you already have is a restock, not an error.
                new_qty = row["quantity"] + quantity
                conn.execute(
                    "UPDATE materials SET quantity=?, unit=?, category=?,"
                    " location=COALESCE(?,location), notes=COALESCE(?,notes),"
                    " unit_price=COALESCE(?,unit_price), updated_at=? WHERE name=?",
                    (new_qty, unit, category, location, notes, unit_price, now, name),
                )
                conn.execute(
                    "INSERT INTO movements (name,delta,reason,ts) VALUES (?,?,?,?)",
                    (name, quantity, "restock", now),
                )
                conn.commit()
                return f"{name}: {row['quantity']:g} -> {new_qty:g} {unit}"
            conn.execute(
                "INSERT INTO materials (name,quantity,unit,category,location,notes,unit_price,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (name, quantity, unit, category, location, notes, unit_price or 0, now, now),
            )
            conn.execute(
                "INSERT INTO movements (name,delta,reason,ts) VALUES (?,?,?,?)",
                (name, quantity, "initial", now),
            )
            conn.commit()
            return f"added {name}: {quantity:g} {unit} ({category})"

    def consume(self, name: str, quantity: float, reason: str = "used") -> str:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM materials WHERE name = ?", (name.strip(),)).fetchone()
            if not row:
                return f"no material called {name!r}"
            new_qty = row["quantity"] - quantity
            if new_qty < 0:
                # Report the shortfall rather than silently going negative —
                # the useful answer is "you're 3 short", not "-3".
                return (
                    f"not enough {row['name']}: have {row['quantity']:g} {row['unit']}, "
                    f"need {quantity:g} — short by {abs(new_qty):g}"
                )
            conn.execute(
                "UPDATE materials SET quantity=?, updated_at=? WHERE name=?",
                (new_qty, _now(), row["name"]),
            )
            conn.execute(
                "INSERT INTO movements (name,delta,reason,ts) VALUES (?,?,?,?)",
                (row["name"], -quantity, reason, _now()),
            )
            conn.commit()
            return f"{row['name']}: {row['quantity']:g} -> {new_qty:g} {row['unit']}"

    def list(self, category: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT * FROM materials WHERE category = ? ORDER BY name", (category,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM materials ORDER BY category, name").fetchall()
            return [dict(r) for r in rows]

    def find(self, query: str) -> list[dict[str, Any]]:
        like = f"%{query.strip()}%"
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM materials WHERE name LIKE ? OR notes LIKE ? OR category LIKE ?"
                " ORDER BY name",
                (like, like, like),
            ).fetchall()
            return [dict(r) for r in rows]

    def remove(self, name: str) -> str:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM materials WHERE name = ?", (name.strip(),))
            conn.commit()
            return f"removed {name}" if cur.rowcount else f"no material called {name!r}"

    def can_build(self, needs: dict[str, float]) -> dict[str, Any]:
        """Check a bill of materials against stock. Returns what's missing."""
        have = {m["name"].lower(): m for m in self.list()}
        missing: list[dict[str, Any]] = []
        for name, qty in needs.items():
            row = have.get(name.strip().lower())
            if not row:
                missing.append({"name": name, "need": qty, "have": 0, "short": qty})
            elif row["quantity"] < qty:
                missing.append(
                    {
                        "name": row["name"],
                        "need": qty,
                        "have": row["quantity"],
                        "short": qty - row["quantity"],
                        "unit": row["unit"],
                    }
                )
        return {"can_build": not missing, "missing": missing}
