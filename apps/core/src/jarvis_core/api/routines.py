"""Seeing and steering the things Jarvis does on his own.

Anything that acts without being asked needs somewhere you can look at it.
A routine you cannot inspect is indistinguishable from a bug, and one you
cannot switch off is something you end up muting altogether — which takes the
useful ones with it.

Running one on demand matters more than it looks. Without it the only way to
check the morning briefing is to be awake at half past seven and hope.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from .. import logging as jlog

log = jlog.get(__name__)
router = APIRouter(prefix="/api/routines")


def _describe(routine: Any, book: Any) -> dict[str, Any]:
    last = book._last.get(routine.id)
    return {
        "id": routine.id,
        "name": routine.name,
        "schedule": routine.schedule.describe(),
        "category": routine.category,
        "enabled": routine.enabled,
        "urgent": routine.urgent,
        "runs": routine.runs,
        "last_run": last.isoformat() if last else "",
        "last_error": routine.last_error,
        # Why it was quiet, when it was. Without this a routine that is silent
        # because it is broken is indistinguishable from one that is silent
        # because there was nothing to say.
        "last_outcome": routine.last_outcome,
    }


@router.get("")
async def listing() -> dict[str, Any]:
    from ..routines import get_book

    book = get_book()
    return {"routines": [_describe(r, book) for r in book.routines]}


@router.post("/{routine_id}/run")
async def run_now(routine_id: str) -> dict[str, Any]:
    """Run a routine this second and report what it would have said.

    Deliberately does not mark it as run: this is a rehearsal, and a rehearsal
    that swallows the real morning briefing would be a strange thing to have
    built.
    """
    from ..proactive import get_engine
    from ..routines import get_book

    book = get_book()
    routine = book.find(routine_id)
    if routine is None:
        raise HTTPException(status_code=404, detail=f"no routine called {routine_id!r}")

    from ..routines import Quiet

    try:
        outcome = await routine.action()
        speech = outcome if isinstance(outcome, str) else ""
        why = outcome.reason if isinstance(outcome, Quiet) else ""
        routine.last_error = ""
    except Exception as exc:  # noqa: BLE001
        routine.last_error = str(exc)[:200]
        log.warning("routine.manual_failed", routine=routine_id, error=routine.last_error)
        raise HTTPException(status_code=500, detail=routine.last_error) from exc

    if speech:
        await get_engine()._fan_out({
            "kind": "routine",
            "id": routine.id,
            "category": routine.category,
            "speech": speech,
            "detail": speech,
        })

    return {
        "id": routine.id,
        "said": speech or "",
        "silent": not speech,
        # The useful answer when nothing was said. "It ran and had nothing to
        # report" and "it is broken" look identical from the outside.
        "why": why,
    }


@router.post("/{routine_id}/enable")
async def enable(routine_id: str, body: dict[str, Any]) -> dict[str, Any]:
    from ..routines import get_book

    book = get_book()
    routine = book.find(routine_id)
    if routine is None:
        raise HTTPException(status_code=404, detail=f"no routine called {routine_id!r}")

    routine.enabled = bool(body.get("enabled", True))
    book.save()
    log.info("routine.enabled", routine=routine_id, enabled=routine.enabled)
    return _describe(routine, book)
