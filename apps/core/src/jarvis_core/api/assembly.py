"""REST surface for the 3D assembly viewer.

The solver already worked out where every part goes; this hands that result to
the browser so it can draw it. Transforms come from the stored solve rather than
being recomputed here — one solver, one answer, no chance of the picture and the
printed object disagreeing.

Meshes are served as the same STL files OpenSCAD compiled, so what you rotate on
screen is byte-for-byte what goes to the printer.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from .. import logging as jlog

log = jlog.get(__name__)
router = APIRouter(prefix="/api/assembly")

ASSEMBLIES = Path("data/assemblies")
DESIGNS = Path("data/designs")


def _safe(name: str) -> str:
    """Strip anything that could climb out of the data directory."""
    return "".join(c for c in name if c.isalnum() or c in "-_")


@router.get("")
async def list_assemblies() -> list[dict[str, Any]]:
    """Every assembly that has been solved, newest first."""
    out: list[dict[str, Any]] = []
    if not ASSEMBLIES.is_dir():
        return out
    for meta in ASSEMBLIES.glob("*.json"):
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        out.append(
            {
                "name": data.get("name", meta.stem),
                "parts": data.get("parts", []),
                "steps": data.get("steps", []),
                "unplaced": data.get("unplaced", []),
                "grams": data.get("grams"),
                "volume_cm3": data.get("volume_cm3"),
                "built_at": data.get("built_at"),
                "preview": f"/api/assembly/{meta.stem}/preview",
            }
        )
    out.sort(key=lambda d: d.get("built_at") or "", reverse=True)
    return out


@router.get("/part/{part}")
async def part_mesh(part: str):  # noqa: ANN201
    """The compiled STL for one part — what the viewer actually renders.

    Registered before the /{name} routes on purpose: FastAPI matches in
    declaration order, so the literal prefix has to win.
    """
    from fastapi.responses import FileResponse

    stl = DESIGNS / f"{_safe(part)}.stl"
    if not stl.exists():
        raise HTTPException(status_code=404, detail="no such part mesh")
    return FileResponse(stl, media_type="model/stl")


@router.get("/{name}")
async def get_assembly(name: str) -> dict[str, Any]:
    """Full solve for one assembly, including every part transform."""
    meta = ASSEMBLIES / f"{_safe(name)}.json"
    if not meta.exists():
        raise HTTPException(status_code=404, detail="no such assembly")
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"unreadable assembly: {exc}") from exc

    # Older assemblies were stored before transforms were persisted. Say so
    # plainly rather than letting the viewer draw everything at the origin.
    placements = data.get("placements", [])
    data["has_transforms"] = all("rot" in p and "pos" in p for p in placements) if placements else False
    for p in placements:
        p["mesh"] = f"/api/assembly/part/{_safe(p.get('part', ''))}"
    return data


@router.get("/{name}/preview")
async def assembly_preview(name: str):  # noqa: ANN201
    from fastapi.responses import FileResponse

    png = ASSEMBLIES / f"{_safe(name)}.png"
    if not png.exists():
        raise HTTPException(status_code=404, detail="no preview")
    return FileResponse(png, media_type="image/png")
