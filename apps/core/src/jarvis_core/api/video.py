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


SCRIPT_BRIEF = """You write shot scripts for stickman explainer videos.

Format, exactly:
[Scene 1]
Narrator: one or two spoken sentences.
[Visuals: what is seen -> what the camera does. Exact visible text: SHORT PHRASE.]

Rules that matter:
- Every spoken line begins with a speaker name and a colon. Narration uses
  "Narrator:". Give a character a name only if the piece genuinely has dialogue.
- Everything in brackets is direction and is never spoken aloud.
- Separate two visual beats within one scene with "->".
- "Exact visible text:" is optional and should appear in maybe one scene in
  three. Keep it to a few words in capitals.
- Write for narration: plain, concrete sentences a person can say in one
  breath. No headings, no bullet points, no markdown, no commentary.

Return only the script."""


@router.post("/generate")
async def generate(payload: dict = Body(...)) -> dict[str, Any]:
    """Write a script from a topic.

    Goes through core's LLM router rather than talking to a provider directly,
    because that is where model policy lives and this should follow whatever
    Jarvis is currently configured to use.
    """
    from jarvis_shared.models import Message, SystemBlock

    from ..llm.base import StreamContext
    from ..llm.router import get_router

    topic = str(payload.get("topic", "")).strip()
    if not topic:
        raise HTTPException(status_code=400, detail="give it a topic")

    try:
        minutes = max(0.5, min(15.0, float(payload.get("minutes", 10))))
    except (TypeError, ValueError):
        minutes = 10.0

    # Narration runs near 155 wpm, so ask for the word count the runtime needs
    # rather than a number of scenes — length is what the caller actually cares
    # about, and scene count follows from it.
    words = int(minutes * 155)
    scenes = max(3, int(minutes * 4))

    ask = (
        f"Write a stickman explainer script about: {topic}\n\n"
        f"Target roughly {words} words of spoken narration across about "
        f"{scenes} scenes, so it runs near {minutes:.0f} minutes when read aloud."
    )

    try:
        routed = get_router().route("general")
        ctx = StreamContext(
            messages=[Message(role="user", content=ask)],
            system=[SystemBlock(text=SCRIPT_BRIEF)],
            max_tokens=8192,
        )
        chunks: list[str] = []
        async for event in routed.provider.stream(ctx):
            text = getattr(event, "text", None)
            if isinstance(text, str):
                chunks.append(text)
        script = "".join(chunks).strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("video.generate_failed", error=str(exc)[:200])
        raise HTTPException(status_code=503, detail=f"could not generate: {exc}") from exc

    if not script:
        raise HTTPException(status_code=503, detail="the model returned nothing")

    from mcp_video.script import parse

    parsed = parse(script)
    return {
        "script": script,
        "scenes": len(parsed.scenes),
        "words": parsed.word_count,
        "estimated_seconds": round(parsed.estimated_seconds(), 1),
        "warnings": parsed.warnings,
    }


@router.post("/render")
async def render(payload: dict = Body(...)) -> dict[str, Any]:
    """Start a render from the console.

    The studio could show a script, check it and play the result, but the one
    action in between could only be reached by asking Jarvis out loud. A button
    that writes a script while the obvious action is missing is worse than no
    button at all.
    """
    import asyncio

    from mcp_video.script import parse
    from mcp_video.server import Job, _run, _safe

    script_text = str(payload.get("script", "")).strip()
    if not script_text:
        raise HTTPException(status_code=400, detail="nothing to render")

    parsed = parse(script_text)
    if not parsed.scenes:
        raise HTTPException(status_code=400, detail="that script has no scenes")

    name = _safe(str(payload.get("name") or "untitled"))
    existing = Job.load(name)
    if existing and existing.status not in ("done", "failed"):
        raise HTTPException(status_code=409, detail=f"{name} is already rendering")

    sizes = {"720p": (1280, 720), "1080p": (1920, 1080), "1440p": (2560, 1440)}
    size = sizes.get(str(payload.get("resolution", "1080p")), (1920, 1080))
    try:
        fps = int(payload.get("fps", 30))
    except (TypeError, ValueError):
        fps = 30

    job = Job(name=name, status="queued")
    job.save()
    asyncio.create_task(_run(job, script_text, size, fps, None))

    return {
        "name": name,
        "scenes": len(parsed.scenes),
        "estimated_seconds": round(parsed.estimated_seconds(), 1),
        "render_estimate_minutes": round(parsed.estimated_seconds() * 3.7 / 60, 1),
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
