"""mcp-video — paste a script, get a film.

Rendering runs near 3.7x real time -- measured on a forty-scene film, not on a
bare-scene benchmark -- so a ten-minute video takes over half an hour. `make_video`
starts a job and returns immediately rather than holding an MCP call open until
it times out. Progress is polled, the same shape mcp-coder uses for the same
reason.

`check_script` exists because the cheapest render is the one you do not do: it
reports the cast, the runtime and anything ambiguous before the machine spends
half an hour on a script with a scene that has no narration.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from jarvis_shared.console import navigate
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .pipeline import OUT, VOICES, produce, voice_for
from .script import parse

app = Server("mcp-video")
JOBS = Path("data/videos/jobs")

_RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080), "1440p": (2560, 1440)}


@dataclass
class Job:
    name: str
    status: str = "queued"      # queued | narrating | rendering | encoding | done | failed
    detail: str = ""
    started: float = field(default_factory=time.time)
    finished: float | None = None
    result: dict | None = None

    def save(self) -> None:
        JOBS.mkdir(parents=True, exist_ok=True)
        (JOBS / f"{self.name}.json").write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, name: str) -> "Job | None":
        path = JOBS / f"{name}.json"
        if not path.exists():
            return None
        try:
            return cls(**json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError, TypeError):
            return None


_transcriber = None
_lock = threading.Lock()


def transcriber():
    """Whisper, loaded once and shared.

    Word timings have to come from here: edge-tts emits sentence boundaries
    only, which is not enough to light one word at a time.
    """
    global _transcriber
    with _lock:
        if _transcriber is None:
            from faster_whisper import WhisperModel

            try:
                _transcriber = WhisperModel("base", device="cuda", compute_type="int8_float16")
            except Exception:  # noqa: BLE001
                # CUDA libraries are not always visible to a tool server; CPU is
                # slower but captions matter more than the seconds saved.
                _transcriber = WhisperModel("base", device="cpu", compute_type="int8")
        return _transcriber


def _safe(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "-_" else "-" for c in name.strip().lower())
    return (cleaned or "video")[:60]


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="check_script",
            description=(
                "Read a script without rendering: scenes, cast, estimated runtime, "
                "and anything ambiguous.\n\n"
                "Always do this first. A ten-minute render is a long way to travel to "
                "find out a scene had no narration."
            ),
            inputSchema={
                "type": "object",
                "properties": {"script": {"type": "string"}},
                "required": ["script"],
            },
        ),
        Tool(
            name="make_video",
            description=(
                "Render a script into a finished film and return immediately.\n\n"
                "Format: scenes marked [Scene 1]; spoken lines prefixed with a speaker "
                "and a colon; direction in brackets, for example "
                "[Visuals: a figure walks across a dark plain -> the camera pulls back. "
                "Exact visible text: THE AURORA.]. Bracketed direction is never spoken, "
                "and each speaker gets their own voice.\n\n"
                "Rendering runs near 3.7x real time, so a five-minute film takes "
                "about twenty minutes. Poll video_status rather than waiting."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Name for the film."},
                    "script": {"type": "string"},
                    "resolution": {"type": "string", "enum": list(_RESOLUTIONS)},
                    "fps": {"type": "integer", "description": "24, 30 or 60. Default 30."},
                    "cast": {
                        "type": "object",
                        "description": "Speaker name to voice, e.g. {\"emma\": \"en-GB-SoniaNeural\"}.",
                        "additionalProperties": {"type": "string"},
                    },
                },
                "required": ["name", "script"],
            },
        ),
        Tool(
            name="video_status",
            description="How a render is going, or what it produced.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="list_videos",
            description="Films that have been rendered, with size and duration.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="list_voices",
            description="The voices speakers can be cast to.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


async def _run(job: Job, script_text: str, size, fps: int, cast: dict | None) -> None:
    try:
        script = parse(script_text)

        def progress(stage: str) -> None:
            job.status = stage
            job.save()

        result = await produce(script, job.name, size=size, fps=fps, cast=cast,
                               transcriber=transcriber(), progress=progress)
        job.status = "done"
        job.result = result
        job.finished = time.time()
        job.save()
        await navigate("video")
    except Exception as exc:  # noqa: BLE001
        job.status = "failed"
        job.detail = f"{type(exc).__name__}: {exc}"[:400]
        job.finished = time.time()
        job.save()


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "check_script":
        script = parse(arguments["script"])
        est = script.estimated_seconds()
        lines = [
            f"{len(script.scenes)} scenes, {script.word_count} words",
            f"Estimated runtime: {est/60:.1f} min  (render roughly {est*3.7/60:.0f} min)",
            "",
            "Cast:",
        ]
        lines.extend(f"  {s} -> {voice_for(s)}" for s in script.speakers)
        for scene in script.scenes:
            beats = len(scene.beats)
            shown = f"  [{scene.index}] {len(scene.spoken)} line(s), {beats} beat(s)"
            if scene.on_screen_text:
                shown += f", on screen: {scene.on_screen_text!r}"
            lines.append(shown)
        if script.warnings:
            lines.append("")
            lines.append("Worth checking:")
            lines.extend(f"  {w}" for w in script.warnings)
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "make_video":
        job_name = _safe(arguments["name"])
        existing = Job.load(job_name)
        if existing and existing.status not in ("done", "failed"):
            return [TextContent(type="text", text=f"{job_name} is already rendering.")]

        script = parse(arguments["script"])
        if not script.scenes:
            return [TextContent(type="text", text="That script has no scenes.")]

        size = _RESOLUTIONS.get(arguments.get("resolution", "1080p"), (1920, 1080))
        fps = int(arguments.get("fps", 30))
        cast = {k.lower(): v for k, v in (arguments.get("cast") or {}).items()}

        job = Job(name=job_name, status="queued")
        job.save()
        asyncio.create_task(_run(job, arguments["script"], size, fps, cast))
        await navigate("video")

        est = script.estimated_seconds()
        return [
            TextContent(
                type="text",
                text=(
                    f"Rendering {job_name}: {len(script.scenes)} scenes, "
                    f"~{est/60:.1f} min of film at {size[0]}x{size[1]}/{fps}.\n"
                    f"Expect roughly {est*3.7/60:.0f} minutes. Poll video_status."
                ),
            )
        ]

    if name == "video_status":
        job = Job.load(_safe(arguments["name"]))
        if not job:
            return [TextContent(type="text", text=f"No render called {arguments['name']}.")]
        age = int((job.finished or time.time()) - job.started)
        text = f"{job.name}: {job.status} ({age}s)"
        if job.detail:
            text += f"\n{job.detail}"
        if job.result:
            text += "\n" + "\n".join(f"  {k}: {v}" for k, v in job.result.items())
        return [TextContent(type="text", text=text)]

    if name == "list_videos":
        if not OUT.is_dir():
            return [TextContent(type="text", text="Nothing rendered yet.")]
        rows = [
            f"  {p.stem}: {p.stat().st_size/1_000_000:.1f} MB"
            for p in sorted(OUT.glob("*.mp4"), key=lambda x: -x.stat().st_mtime)
        ]
        return [TextContent(type="text", text="\n".join(rows) or "Nothing rendered yet.")]

    if name == "list_voices":
        known = "\n".join(f"  {k} -> {v}" for k, v in VOICES.items())
        return [
            TextContent(
                type="text",
                text=(
                    f"Pre-cast speakers:\n{known}\n\n"
                    "Any other speaker name gets a stable voice derived from the name, "
                    "so the same character sounds the same across scenes. Override with "
                    "the cast argument."
                ),
            )
        ]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
