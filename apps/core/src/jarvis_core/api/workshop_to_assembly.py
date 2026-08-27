"""Sending a workshop project to the assembly bench.

The chemistry bench has had a "send to lab" button since it was built: a canvas
of liquids becomes an ordered procedure. The workshop had no equivalent, so
parts arranged on the bench and the assembly that fits them together were two
places you had to walk between by voice.

The gap the button has to cross is real, though. A chemistry canvas already
holds everything a procedure needs — names and amounts. A workshop part is a
name and a quantity on a flat bench, while the assembler needs a solid with
declared mating anchors. So this reports honestly rather than pretending: parts
that have been built and have anchors go; parts that are only a name on the
bench are named, with the reason.

Same ordering rule as the chemistry side — one route, whether the request comes
from a button or from someone saying it out loud.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from .. import logging as jlog

log = jlog.get(__name__)
router = APIRouter(prefix="/api/workshop")

DESIGNS = Path("data/designs")


def _projects():
    import os

    from mcp_workshop.store import ProjectStore

    return ProjectStore(os.environ.get("JARVIS_WORKSHOP_DB", "data/projects.db"))


def anchors_for(part: str) -> int:
    """How many mating anchors a built part declares.

    Zero means it exists as a solid but nothing has said where it joins, which
    is a different problem from the part not existing at all — and the two need
    different advice.
    """
    meta = DESIGNS / f"{part}.json"
    if not meta.is_file():
        return -1
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return -1
    anchors = data.get("anchors")
    return len(anchors) if isinstance(anchors, list) else 0


def sort_parts(names: list[str]) -> dict[str, list[str]]:
    """Split bench parts into what can be assembled and what cannot, with why."""
    ready: list[str] = []
    no_anchors: list[str] = []
    not_built: list[str] = []

    from mcp_cad.hardware import make

    for name in names:
        # Standard hardware is filed under its generated name, not under what
        # somebody typed on the bench: "M3 bolts" becomes m3x12-cap-screw.
        part = make(name)
        slug = part.name if part else "".join(c for c in name if c.isalnum() or c in "-_")
        count = anchors_for(slug) if slug else -1
        if count > 0:
            ready.append(slug)
        elif count == 0:
            no_anchors.append(name)
        else:
            not_built.append(name)
    return {"ready": ready, "no_anchors": no_anchors, "not_built": not_built}


async def _build_standard(names: list[str]) -> list[str]:
    """Generate any of these that are standard hardware. Returns what was made.

    Anything that is not standard is left alone rather than invented — a
    "phone stand" wants designing, and a made-up solid in an assembly is worse
    than an honest gap.
    """
    from mcp_cad.hardware import make
    from mcp_cad.server import call_tool as cad_tool

    built: list[str] = []
    for name in names:
        part = make(name)
        if part is None:
            continue
        try:
            await cad_tool("build_hardware", {"designation": name})
            built.append(part.name)
        except Exception:  # noqa: BLE001
            log.warning("hardware.build_failed", part=name)
    return built


@router.post("/projects/{pid}/assemble")
async def assemble_project(pid: str) -> dict[str, Any]:
    """Take the parts on the bench and fit together the ones that can be."""
    project = _projects().get(pid)
    if project is None:
        raise HTTPException(status_code=404, detail="no such project")

    parts = [str(p.get("name", "")).strip() for p in project.get("parts", []) if p.get("name")]
    if not parts:
        raise HTTPException(status_code=400, detail="there is nothing on the bench")

    sorted_parts = sort_parts(parts)

    # Standard hardware does not want designing, it wants looking up. Reporting
    # "M3 bolts not built yet" and stopping made the user go and model a screw
    # that ISO specified decades ago.
    if sorted_parts["not_built"]:
        made = await _build_standard(sorted_parts["not_built"])
        if made:
            sorted_parts = sort_parts(parts)
            sorted_parts["generated"] = made

    if not sorted_parts["ready"]:
        # Not an error — the bench is full, just not of things that can be
        # fitted together yet. Saying which and why is the useful answer.
        return {
            "assembled": False,
            "name": "",
            "reason": "none of these parts are ready to assemble",
            **sorted_parts,
        }

    from mcp_assembly.server import call_tool as assembly_tool

    name = str(project.get("name") or "bench").replace(" ", "-").lower()
    result = await assembly_tool(
        "auto_assemble", {"name": name, "parts": sorted_parts["ready"]}
    )
    text = "\n".join(block.text for block in result if getattr(block, "text", ""))

    log.info(
        "workshop.assembled",
        project=pid, ready=len(sorted_parts["ready"]),
        skipped=len(sorted_parts["no_anchors"]) + len(sorted_parts["not_built"]),
    )
    return {"assembled": True, "name": name, "detail": text[:2000], **sorted_parts}


@router.get("/projects/{pid}/assemblable")
async def assemblable(pid: str) -> dict[str, Any]:
    """Whether the button should be live, and what it would do.

    Asked before anything is sent so the console can grey the button out with a
    reason attached, rather than letting someone press it and be told no.
    """
    project = _projects().get(pid)
    if project is None:
        raise HTTPException(status_code=404, detail="no such project")

    parts = [str(p.get("name", "")).strip() for p in project.get("parts", []) if p.get("name")]
    return {"parts": len(parts), **sort_parts(parts)}
