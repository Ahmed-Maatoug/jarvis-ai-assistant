"""REST surface for the chemical shelf and the lab bench.

The browser cannot speak MCP, so the same SQLite file and the same formulation
JSON the tool servers write are exposed here. One store, two doors — say "add a
litre of isopropyl" out loud and it appears on the shelf; the bench animates the
formulation the solver already wrote.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException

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


@router.post("/chemicals")
async def add_chemical(payload: dict = Body(...)) -> dict[str, Any]:
    """Put something on the shelf from the console.

    The same store the tool server writes to, so a substance added by hand and
    one added by voice are the same row - there is no second inventory.
    """
    name = str(payload.get("name", "")).strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    try:
        quantity = float(payload.get("quantity", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="quantity must be a number") from None

    item = _store().add(
        name=name,
        quantity=quantity,
        unit=str(payload.get("unit", "ml")),
        formula=str(payload.get("formula", "")),
        cas=str(payload.get("cas", "")),
        concentration=str(payload.get("concentration", "")),
        hazard=str(payload.get("hazard", "")),
        location=str(payload.get("location", "")),
        notes=str(payload.get("notes", "")),
    )
    return item


@router.post("/chemicals/use")
async def use_chemical(payload: dict = Body(...)) -> dict[str, Any]:
    """Take some off the shelf. Refuses rather than going negative."""
    name = str(payload.get("name", "")).strip()
    try:
        amount = float(payload.get("amount", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="amount must be a number") from None

    ok, message = _store().use(name, amount, str(payload.get("reason", "console")))
    if not ok:
        raise HTTPException(status_code=409, detail=message)
    return {"ok": True, "message": message}


@router.delete("/chemicals/{name}")
async def remove_chemical(name: str) -> dict[str, Any]:
    if not _store().remove(name):
        raise HTTPException(status_code=404, detail="not on the shelf")
    return {"ok": True}


# ---------------------------------------------------------------- projects


def _projects():
    from mcp_chemicals.projects import ChemProjectStore

    return ChemProjectStore("data/chem-projects.db")


@router.get("/mixes")
async def list_mixes() -> list[dict[str, Any]]:
    try:
        return _projects().list()
    except Exception as exc:  # noqa: BLE001
        log.warning("lab.mixes_failed", error=str(exc)[:200])
        return []


@router.post("/mixes")
async def create_mix(payload: dict = Body(...)) -> dict[str, Any]:
    store = _projects()
    created = store.create(
        payload.get("name") or "Untitled mix", payload.get("vessel") or "beaker"
    )
    return store.get(created["id"]) or created


@router.get("/mixes/current")
async def current_mix() -> dict[str, Any]:
    """The open project, with its safety warnings alongside."""
    try:
        store = _projects()
        project = store.current()
        project["warnings"] = store.warnings(project["id"])
        return project
    except Exception as exc:  # noqa: BLE001
        log.warning("lab.current_mix_failed", error=str(exc)[:200])
        return {"id": "", "name": "Untitled mix", "liquids": [], "warnings": []}


@router.put("/mixes/{pid}")
async def save_mix(pid: str, payload: dict = Body(...)) -> dict[str, Any]:
    """Persist a rename, a vessel change, or dragged positions."""
    store = _projects()
    result = store.save(pid, payload.get("name"), payload.get("liquids"), payload.get("vessel"))
    if result != "saved":
        raise HTTPException(status_code=404, detail=result)
    project = store.get(pid) or {}
    project["warnings"] = store.warnings(pid)
    return project


@router.post("/mixes/{pid}/open")
async def open_mix(pid: str) -> dict[str, Any]:
    store = _projects()
    if not store.get(pid):
        raise HTTPException(status_code=404, detail="no such project")
    store.set_current(pid)
    project = store.current()
    project["warnings"] = store.warnings(project["id"])
    return project


@router.delete("/mixes/{pid}")
async def delete_mix(pid: str) -> dict[str, str]:
    return {"result": _projects().delete(pid)}


@router.post("/mixes/{pid}/formulate")
async def formulate_mix(pid: str) -> dict[str, Any]:
    """Turn a canvas into an ordered procedure on the bench.

    Same ordering the tool uses — solvent first, most reactive last — so a mix
    sent from the console and one sent by voice produce the same procedure.
    """
    from mcp_lab.formulations import Formulation, Step, colour_for, unused_name
    from mcp_lab.server import _ADD_ORDER

    project = _projects().get(pid)
    if not project:
        raise HTTPException(status_code=404, detail="no such project")
    if not project["liquids"]:
        raise HTTPException(status_code=400, detail="that project's canvas is empty")

    form = Formulation(
        name=unused_name(project["name"].replace(" ", "-").lower()),
        vessel=project.get("vessel", "beaker"),
        notes=f"From the chemistry bench: {project['name']}",
    )
    for entry in sorted(
        project["liquids"], key=lambda e: _ADD_ORDER.get(e.get("hazard", ""), 5)
    ):
        hazard = entry.get("hazard", "unknown")
        form.steps.append(
            Step(
                action="pour",
                chemical=entry["name"],
                amount=float(entry.get("amount", 0)),
                unit=entry.get("unit", "ml"),
                hazard=hazard,
                colour=colour_for(hazard),
            )
        )
        form.steps.append(Step(action="stir", seconds=20, note="until uniform"))

    from mcp_chemicals.hazards import check_mixture

    form.warnings = check_mixture(
        [(e["name"], e.get("hazard", "unknown")) for e in project["liquids"]]
    )
    form.save()

    # Bring the bench up, so pressing the button shows you the result.
    try:
        from jarvis_shared.console import navigate

        await navigate("lab")
    except Exception:  # noqa: BLE001
        pass

    return {"name": form.name, "steps": len(form.steps), "warnings": form.warnings}


# ---------------------------------------------------------------- formulations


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

    from mcp_lab.reactions import predict

    outcome = predict(
        [(x.chemical, x.amount, x.unit) for x in form.steps if x.action == "pour"],
        form.warnings,
    )

    return {
        "outcome": {
            "product": outcome.product,
            "appearance": outcome.appearance,
            "succeeded": outcome.succeeded,
            "observations": outcome.observations,
            "verdict": outcome.verdict,
        },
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
