"""Chemical inventory — what is on the shelf, how much, and how dangerous.

Same shape as the materials store, because it is the same problem: you cannot
plan a build, or a formulation, without knowing what you actually have. The
differences are the ones chemistry forces — a concentration is not optional
information, and every substance carries a hazard class that decides what it
may be stored beside.

Quantities are decremented through `use`, which records a movement, so the
question "where did that litre go" always has an answer.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .hazards import classify, storage_advice

SCHEMA = """
CREATE TABLE IF NOT EXISTS chemicals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL UNIQUE COLLATE NOCASE,
    formula       TEXT,
    cas           TEXT,
    quantity      REAL NOT NULL DEFAULT 0,
    unit          TEXT NOT NULL DEFAULT 'ml',
    concentration TEXT,
    hazard        TEXT NOT NULL DEFAULT 'unknown',
    location      TEXT,
    notes         TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chem_hazard ON chemicals(hazard);

CREATE TABLE IF NOT EXISTS chem_movements (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    name   TEXT NOT NULL,
    delta  REAL NOT NULL,
    reason TEXT,
    ts     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chem_mov_name ON chem_movements(name);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChemicalStore:
    def __init__(self, db_path: str | Path = "data/chemicals.db") -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._db.commit()

    # ------------------------------------------------------------- writes

    def add(
        self,
        name: str,
        quantity: float,
        unit: str = "ml",
        formula: str = "",
        cas: str = "",
        concentration: str = "",
        hazard: str = "",
        location: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        """Add a substance, or top up one already on the shelf."""
        # An unstated hazard class is inferred rather than left blank: a blank
        # would read as "safe", which is the one thing it must never mean.
        hazard = (hazard or classify(name)).lower()
        now = _now()

        existing = self.get(name)
        if existing:
            new_qty = existing["quantity"] + quantity
            self._db.execute(
                "UPDATE chemicals SET quantity=?, updated_at=? WHERE name=? COLLATE NOCASE",
                (new_qty, now, name),
            )
            self._log(name, quantity, "restock")
            self._db.commit()
            return self.get(name)  # type: ignore[return-value]

        self._db.execute(
            """INSERT INTO chemicals
               (name, formula, cas, quantity, unit, concentration, hazard,
                location, notes, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (name, formula, cas, quantity, unit, concentration, hazard,
             location, notes, now, now),
        )
        self._log(name, quantity, "initial")
        self._db.commit()
        return self.get(name)  # type: ignore[return-value]

    def use(self, name: str, amount: float, reason: str = "used") -> tuple[bool, str]:
        """Consume some. Refuses rather than going negative."""
        row = self.get(name)
        if not row:
            return False, f"no {name} on the shelf"
        if amount > row["quantity"]:
            return False, (
                f"only {row['quantity']:g} {row['unit']} of {name} left, "
                f"{amount:g} requested"
            )
        self._db.execute(
            "UPDATE chemicals SET quantity=quantity-?, updated_at=? WHERE name=? COLLATE NOCASE",
            (amount, _now(), name),
        )
        self._log(name, -amount, reason)
        self._db.commit()
        remaining = row["quantity"] - amount
        return True, f"used {amount:g} {row['unit']} of {name}; {remaining:g} left"

    def remove(self, name: str) -> bool:
        cur = self._db.execute("DELETE FROM chemicals WHERE name=? COLLATE NOCASE", (name,))
        self._db.commit()
        return cur.rowcount > 0

    def _log(self, name: str, delta: float, reason: str) -> None:
        self._db.execute(
            "INSERT INTO chem_movements (name, delta, reason, ts) VALUES (?,?,?,?)",
            (name, delta, reason, _now()),
        )

    # ------------------------------------------------------------- reads

    def get(self, name: str) -> dict[str, Any] | None:
        row = self._db.execute(
            "SELECT * FROM chemicals WHERE name=? COLLATE NOCASE", (name,)
        ).fetchone()
        return dict(row) if row else None

    def list_all(self) -> list[dict[str, Any]]:
        rows = self._db.execute("SELECT * FROM chemicals ORDER BY name COLLATE NOCASE").fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["storage_advice"] = storage_advice(item["hazard"])
            out.append(item)
        return out

    def find(self, query: str) -> list[dict[str, Any]]:
        like = f"%{query}%"
        rows = self._db.execute(
            """SELECT * FROM chemicals
               WHERE name LIKE ? COLLATE NOCASE
                  OR formula LIKE ? COLLATE NOCASE
                  OR cas LIKE ?
               ORDER BY name COLLATE NOCASE""",
            (like, like, like),
        ).fetchall()
        return [dict(r) for r in rows]

    def have(self, needed: list[tuple[str, float]]) -> tuple[bool, list[str]]:
        """Whether every (name, amount) is in stock. Returns what falls short."""
        short: list[str] = []
        for name, amount in needed:
            row = self.get(name)
            if not row:
                short.append(f"{name}: none on the shelf (need {amount:g})")
            elif row["quantity"] < amount:
                short.append(
                    f"{name}: have {row['quantity']:g} {row['unit']}, need {amount:g}"
                )
        return (not short), short

    def movements(self, name: str, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT * FROM chem_movements WHERE name=? COLLATE NOCASE ORDER BY id DESC LIMIT ?",
            (name, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        self._db.close()
