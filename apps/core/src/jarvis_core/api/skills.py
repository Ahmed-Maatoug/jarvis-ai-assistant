"""Skills console — run tools directly, and keep their output out of the chat.

A scraped page or a folder listing is reference material, not conversation. Put
it in the transcript and it drowns the thing you actually said; worse, it gets
read aloud. So every tool invocation — whether you triggered it here or Jarvis
called it mid-sentence — is recorded to its own log, and the console reads from
that.

The conversation keeps the answer. This keeps the evidence.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from .. import logging as jlog

log = jlog.get(__name__)
router = APIRouter(prefix="/api/skills")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS invocations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    server     TEXT NOT NULL,
    tool       TEXT NOT NULL,
    args       TEXT NOT NULL,
    result     TEXT,
    is_error   INTEGER NOT NULL DEFAULT 0,
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    source     TEXT NOT NULL DEFAULT 'console'
);
CREATE INDEX IF NOT EXISTS idx_inv_ts ON invocations(ts);
"""

# Results can be enormous (a full page of HTML text). Store a generous slice —
# enough to be useful, bounded enough that the log stays fast.
MAX_RESULT_CHARS = 20_000
_lock = threading.Lock()
_registry: Any = None


def set_registry(registry: Any) -> None:
    global _registry
    _registry = registry


def _db() -> sqlite3.Connection:
    path = Path("data/skills.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.executescript(_SCHEMA)
    return conn


def record(
    server: str,
    tool: str,
    args: dict,
    result: str = "",
    is_error: bool = False,
    elapsed_ms: int = 0,
    source: str = "console",
) -> None:
    """Log one tool invocation. Never raises — logging must not break a turn."""
    try:
        with _lock, _db() as conn:
            conn.execute(
                "INSERT INTO invocations (ts,server,tool,args,result,is_error,elapsed_ms,source)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).isoformat(),
                    server,
                    tool,
                    json.dumps(args, default=str)[:4000],
                    (result or "")[:MAX_RESULT_CHARS],
                    int(is_error),
                    elapsed_ms,
                    source,
                ),
            )
            conn.commit()
    except Exception as exc:  # noqa: BLE001
        log.warning("skills.record_failed", error=str(exc)[:150])


@router.get("")
async def list_skills() -> list[dict[str, Any]]:
    """Every tool available, grouped by the server that provides it."""
    if _registry is None:
        return []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for spec in _registry.all_tools():
        grouped.setdefault(spec.server, []).append(
            {
                "name": spec.name,
                "description": spec.description,
                "schema": spec.input_schema,
                "risk": spec.risk,
                "requires_confirmation": spec.requires_confirmation,
            }
        )
    return [
        {"server": server, "tools": sorted(tools, key=lambda t: t["name"])}
        for server, tools in sorted(grouped.items())
    ]


@router.post("/invoke")
async def invoke(payload: dict = Body(...)) -> dict[str, Any]:
    """Run one tool directly and return its raw output."""
    if _registry is None:
        raise HTTPException(status_code=503, detail="tool registry unavailable")

    tool = (payload.get("tool") or "").strip()
    args = payload.get("args") or {}
    if not tool:
        raise HTTPException(status_code=400, detail="tool is required")

    found = _registry.find(tool)
    if not found:
        raise HTTPException(status_code=404, detail=f"no tool called {tool!r}")
    client, ref = found

    started = time.perf_counter()
    try:
        result, is_error = await client.call(tool, args)
    except Exception as exc:  # noqa: BLE001
        elapsed = int((time.perf_counter() - started) * 1000)
        record(ref.server, tool, args, str(exc)[:2000], True, elapsed)
        raise HTTPException(status_code=500, detail=str(exc)[:300]) from exc

    elapsed = int((time.perf_counter() - started) * 1000)
    record(ref.server, tool, args, result, is_error, elapsed)
    return {
        "tool": tool,
        "server": ref.server,
        "result": result[:MAX_RESULT_CHARS],
        "is_error": is_error,
        "elapsed_ms": elapsed,
        "truncated": len(result) > MAX_RESULT_CHARS,
    }


@router.get("/log")
async def recent(limit: int = 40, server: str | None = None) -> list[dict[str, Any]]:
    try:
        with _lock, _db() as conn:
            if server:
                rows = conn.execute(
                    "SELECT * FROM invocations WHERE server=? ORDER BY id DESC LIMIT ?",
                    (server, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM invocations ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(r) for r in rows]
    except Exception:  # noqa: BLE001
        return []


@router.delete("/log")
async def clear_log() -> dict[str, str]:
    try:
        with _lock, _db() as conn:
            conn.execute("DELETE FROM invocations")
            conn.commit()
        return {"result": "cleared"}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)[:200]) from exc
