"""REST surface for the workshop console.

The browser can't speak MCP, so the same SQLite files the tool servers write to
are exposed over HTTP here. Both paths stay in sync because there's one store,
not two: say "I have 40 M3 bolts" out loud and it appears on the canvas; drag a
part in and Jarvis can reason about it on the next question.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from .. import logging as jlog

log = jlog.get(__name__)
router = APIRouter(prefix="/api/workshop")

MATERIALS_DB = "data/materials.db"
LAYOUT_FILE = Path("data/workshop-layout.json")


def _store():
    from mcp_materials.store import MaterialStore

    return MaterialStore(MATERIALS_DB)


@router.get("/materials")
async def list_materials() -> list[dict[str, Any]]:
    try:
        return _store().list()
    except Exception as exc:  # noqa: BLE001
        log.warning("workshop.list_failed", error=str(exc)[:200])
        return []


@router.post("/materials")
async def add_material(payload: dict = Body(...)) -> dict[str, str]:
    name = (payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    try:
        message = _store().add(
            name,
            float(payload.get("quantity") or 0),
            payload.get("unit") or "pcs",
            payload.get("category") or "general",
            payload.get("location"),
            payload.get("notes"),
        )
        return {"result": message}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)[:200]) from exc


@router.delete("/materials/{name}")
async def remove_material(name: str) -> dict[str, str]:
    return {"result": _store().remove(name)}


@router.post("/can-build")
async def can_build(payload: dict = Body(...)) -> dict[str, Any]:
    """Check a parts list against stock. Drives the live shortfall indicator."""
    needs = payload.get("needs") or {}
    try:
        return _store().can_build({k: float(v) for k, v in needs.items()})
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)[:200]) from exc


@router.put("/materials/{name}/quantity")
async def set_quantity(name: str, payload: dict = Body(...)) -> dict[str, str]:
    """Set stock to an exact figure, rather than adding to it.

    `add` accumulates, which is right for restocking but wrong for "I counted,
    there are twelve" — so the delta is worked out here.
    """
    target = float(payload.get("quantity", 0))
    store = _store()
    existing = [m for m in store.list() if m["name"].lower() == name.strip().lower()]
    if not existing:
        return {"result": store.add(name, target, payload.get("unit") or "pcs")}
    return {"result": store.add(name, target - existing[0]["quantity"], existing[0]["unit"])}


def _projects():
    from mcp_workshop.store import ProjectStore

    return ProjectStore("data/projects.db")


@router.get("/projects")
async def list_projects() -> list[dict[str, Any]]:
    try:
        return _projects().list()
    except Exception as exc:  # noqa: BLE001
        log.warning("workshop.projects_failed", error=str(exc)[:200])
        return []


@router.post("/projects")
async def create_project(payload: dict = Body(...)) -> dict[str, Any]:
    return _projects().create(payload.get("name") or "Untitled build")


@router.get("/projects/current")
async def current_project() -> dict[str, Any]:
    try:
        return _projects().current()
    except Exception:  # noqa: BLE001
        return {"id": "", "name": "Untitled build", "parts": []}


@router.put("/projects/{pid}")
async def update_project(pid: str, payload: dict = Body(...)) -> dict[str, str]:
    return {"result": _projects().save(pid, payload.get("name"), payload.get("parts"))}


@router.post("/projects/{pid}/open")
async def open_project(pid: str) -> dict[str, Any]:
    store = _projects()
    store.set_current(pid)
    return store.current()


@router.post("/projects/{pid}/duplicate")
async def duplicate_project(pid: str) -> dict[str, Any]:
    return _projects().duplicate(pid) or {}


@router.delete("/projects/{pid}")
async def delete_project(pid: str) -> dict[str, str]:
    return {"result": _projects().delete(pid)}


# Legacy single-layout endpoints, kept so an older console keeps working.
@router.get("/layout")
async def get_layout() -> dict[str, Any]:
    try:
        return _projects().current()
    except Exception:  # noqa: BLE001
        return {"parts": [], "name": "Untitled build"}


@router.put("/layout")
async def save_layout(payload: dict = Body(...)) -> dict[str, str]:
    store = _projects()
    proj = store.current()
    return {"result": store.save(proj["id"], payload.get("name"), payload.get("parts"))}


@router.get("/designs")
async def list_designs() -> list[dict[str, Any]]:
    """Parts Jarvis has modelled, so they can be dragged onto the canvas."""
    out: list[dict[str, Any]] = []
    designs = Path("data/designs")
    if not designs.is_dir():
        return out
    for meta in sorted(designs.glob("*.json")):
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            data["preview"] = f"/api/workshop/designs/{meta.stem}/preview"
            out.append(data)
        except Exception:  # noqa: BLE001
            continue
    return out


@router.get("/designs/{name}/preview")
async def design_preview(name: str):  # noqa: ANN201
    from fastapi.responses import FileResponse

    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    png = Path("data/designs") / f"{safe}.png"
    if not png.exists():
        raise HTTPException(status_code=404, detail="no preview")
    return FileResponse(png, media_type="image/png")
