"""Reminders and recurring routines.

Times are stored as UTC ISO strings but *scheduled* against local wall-clock,
because "remind me at 8am" means 8am where you are, not a fixed instant. Local
time is what the user means; UTC is only how it's written down.

A reminder that is due while nothing is listening is held, not dropped. Missing
a reminder is the one failure this feature cannot have — so nothing is marked
delivered until something has actually announced it.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    text        TEXT NOT NULL,
    due_at      TEXT NOT NULL,         -- local ISO, no timezone suffix
    recurrence  TEXT,                  -- NULL | daily | weekdays | weekly | hourly:N
    category    TEXT NOT NULL DEFAULT 'general',
    active      INTEGER NOT NULL DEFAULT 1,
    fired_count INTEGER NOT NULL DEFAULT 0,
    last_fired  TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rem_due ON reminders(active, due_at);
"""

_FMT = "%Y-%m-%dT%H:%M:%S"


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


class ReminderStore:
    def __init__(self, db_path: str | Path = "data/reminders.db") -> None:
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

    # --- creating ---

    def add(
        self,
        text: str,
        due_at: datetime,
        recurrence: str | None = None,
        category: str = "general",
    ) -> str:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO reminders (text,due_at,recurrence,category,created_at)"
                " VALUES (?,?,?,?,?)",
                (
                    text.strip(),
                    due_at.strftime(_FMT),
                    recurrence,
                    category,
                    _now().strftime(_FMT),
                ),
            )
            conn.commit()
            when = due_at.strftime("%A %d %b at %H:%M")
            repeat = f", repeating {recurrence}" if recurrence else ""
            return f"reminder #{cur.lastrowid} set for {when}{repeat}"

    # --- firing ---

    def due(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Reminders that have come due and not yet been announced."""
        now = now or _now()
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM reminders WHERE active=1 AND due_at <= ? ORDER BY due_at",
                (now.strftime(_FMT),),
            ).fetchall()
            return [dict(r) for r in rows]

    def mark_fired(self, reminder_id: int, now: datetime | None = None) -> None:
        """Record delivery, and roll a recurring reminder to its next slot."""
        now = now or _now()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
            if not row:
                return
            nxt = _next_occurrence(row["due_at"], row["recurrence"], now)
            if nxt is None:
                conn.execute(
                    "UPDATE reminders SET active=0, fired_count=fired_count+1, last_fired=?"
                    " WHERE id=?",
                    (now.strftime(_FMT), reminder_id),
                )
            else:
                conn.execute(
                    "UPDATE reminders SET due_at=?, fired_count=fired_count+1, last_fired=?"
                    " WHERE id=?",
                    (nxt.strftime(_FMT), now.strftime(_FMT), reminder_id),
                )
            conn.commit()

    # --- managing ---

    def list(self, include_done: bool = False) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            sql = "SELECT * FROM reminders"
            if not include_done:
                sql += " WHERE active=1"
            rows = conn.execute(sql + " ORDER BY due_at").fetchall()
            return [dict(r) for r in rows]

    def cancel(self, reminder_id: int) -> str:
        with self._lock, self._connect() as conn:
            cur = conn.execute("UPDATE reminders SET active=0 WHERE id=?", (reminder_id,))
            conn.commit()
            return f"cancelled reminder #{reminder_id}" if cur.rowcount else "no such reminder"

    def snooze(self, reminder_id: int, minutes: int) -> str:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
            if not row:
                return "no such reminder"
            nxt = _now() + timedelta(minutes=minutes)
            conn.execute(
                "UPDATE reminders SET due_at=?, active=1 WHERE id=?", (nxt.strftime(_FMT), reminder_id)
            )
            conn.commit()
            return f"snoozed until {nxt.strftime('%H:%M')}"


def _next_occurrence(due_at: str, recurrence: str | None, now: datetime) -> datetime | None:
    """Where a recurring reminder lands next. None means it's finished."""
    if not recurrence:
        return None
    base = datetime.strptime(due_at, _FMT)

    if recurrence.startswith("hourly:"):
        try:
            hours = max(1, int(recurrence.split(":", 1)[1]))
        except ValueError:
            hours = 1
        nxt = base + timedelta(hours=hours)
        while nxt <= now:
            nxt += timedelta(hours=hours)
        return nxt

    step = {"daily": 1, "weekly": 7}.get(recurrence, 1)
    nxt = base + timedelta(days=step)
    while nxt <= now:
        nxt += timedelta(days=step)

    if recurrence == "weekdays":
        # Skip the weekend rather than firing on Saturday and Sunday.
        while nxt.weekday() >= 5:
            nxt += timedelta(days=1)
    return nxt
