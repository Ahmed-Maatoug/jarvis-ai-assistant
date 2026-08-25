"""REST surface for the video studio.

The browser cannot speak MCP, so the same job files and rendered films the tool
server writes are exposed here. Finished videos are streamed with range support
because a browser will not scrub a file it cannot seek in — without it the
player can only ever play from the start.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse

from .. import logging as jlog

log = jlog.get(__name__)
router = APIRouter(prefix="/api/video")

VIDEOS = Path("data/videos")
JOBS = VIDEOS / "jobs"


def _safe(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in "-_")


@router.get("/films")
async def films() -> list[dict[str, Any]]:
    """Rendered films, newest first."""
    if not VIDEOS.is_dir():
        return []
    out = []
    for p in sorted(VIDEOS.glob("*.mp4"), key=lambda x: -x.stat().st_mtime):
        out.append({
            "name": p.stem,
            "bytes": p.stat().st_size,
            "modified": p.stat().st_mtime,
            "url": f"/api/video/film/{p.stem}",
        })
    return out


@router.get("/jobs")
async def jobs() -> list[dict[str, Any]]:
    """Every render, running or finished."""
    import json

    if not JOBS.is_dir():
        return []
    out = []
    for p in sorted(JOBS.glob("*.json"), key=lambda x: -x.stat().st_mtime):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            continue
    return out


@router.post("/check")
async def check(payload: dict = Body(...)) -> dict[str, Any]:
    """Read a script without rendering it.

    Cheap enough to run on every keystroke pause, which is the point: the cast
    and runtime should be visible while writing, not after a render.
    """
    from mcp_video.pipeline import voice_for
    from mcp_video.script import parse

    script = parse(str(payload.get("script", "")))
    return {
        "scenes": [
            {
                "index": s.index,
                "lines": [{"speaker": x.speaker, "text": x.text} for x in s.spoken],
                "beats": s.beats,
                "on_screen_text": s.on_screen_text,
            }
            for s in script.scenes
        ],
        "cast": [{"speaker": s, "voice": voice_for(s)} for s in script.speakers],
        "words": script.word_count,
        "estimated_seconds": round(script.estimated_seconds(), 1),
        "warnings": script.warnings,
    }


@router.get("/film/{name}")
async def film(name: str, request: Request):  # noqa: ANN201
    """Stream a finished film.

    FileResponse handles range requests, which is what lets the browser scrub
    rather than only play from the beginning.
    """
    path = VIDEOS / f"{_safe(name)}.mp4"
    if not path.exists():
        raise HTTPException(status_code=404, detail="no such film")
    return FileResponse(path, media_type="video/mp4", filename=f"{path.stem}.mp4")


@router.delete("/film/{name}")
async def delete_film(name: str) -> dict[str, Any]:
    path = VIDEOS / f"{_safe(name)}.mp4"
    if not path.exists():
        raise HTTPException(status_code=404, detail="no such film")
    path.unlink()
    (JOBS / f"{_safe(name)}.json").unlink(missing_ok=True)
    return {"ok": True}
