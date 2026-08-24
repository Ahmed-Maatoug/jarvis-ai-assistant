"""REST surface for the chemical shelf and the lab bench.

The browser cannot speak MCP, so the same SQLite file and the same formulation
JSON the tool servers write are exposed here. One store, two doors — say "add a
litre of isopropyl" out loud and it appears on the shelf; the bench animates the
formulation the solver already wrote.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from .. import logging as jlog

log = jlog.get(__name__)
router = APIRouter(prefix="/api/lab")

CHEMICALS_DB = "data/chemicals.db"


def _store():
    from mcp_chemicals.store import ChemicalStore

    return ChemicalStore(CHEMICALS_DB)


@router.get("/chemicals")
async def chemicals() -> list[dict[str, Any]]:
    """Everything on the shelf, with hazard class and storage advice."""
    try:
        return _store().list_all()
    except Exception as exc:  # noqa: BLE001
        log.warning("lab.chemicals_failed", error=str(exc)[:200])
        return []


@router.get("/formulations")
async def formulations() -> list[dict[str, Any]]:
    """Every recipe on the bench, newest first."""
    from mcp_lab.formulations import Formulation

    return [
        {
            "name": f.name,
            "vessel": f.vessel,
            "notes": f.notes,
            "steps": len(f.steps),
            "warnings": f.warnings,
            "updated_at": f.updated_at,
        }
        for f in Formulation.all()
    ]


@router.get("/formulations/{name}")
async def formulation(name: str) -> dict[str, Any]:
    """One recipe in full — the step list the bench animates from."""
    from mcp_lab.formulations import Formulation

    form = Formulation.load(name)
    if form is None:
        raise HTTPException(status_code=404, detail="no such formulation")

    store = _store()
    totals = form.totals()
    in_stock, short = store.have(totals)

    return {
        "name": form.name,
        "vessel": form.vessel,
        "notes": form.notes,
        "warnings": form.warnings,
        "in_stock": in_stock,
        "short": short,
        "totals": [{"chemical": c, "amount": a} for c, a in totals],
        "steps": [
            {
                "action": s.action,
                "chemical": s.chemical,
                "amount": s.amount,
                "unit": s.unit,
                "seconds": s.seconds,
                "note": s.note,
                "hazard": s.hazard,
                "colour": s.colour,
                "describe": s.describe(i + 1),
            }
            for i, s in enumerate(form.steps)
        ],
    }
