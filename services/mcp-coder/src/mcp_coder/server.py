"""mcp-coder — Jarvis writes software for you.

Describe a thing you want built; a Claude coding agent builds it in a sandbox,
and you look at what came out before any of it touches a real directory.

The shape here is deliberate. Coding runs are slow — minutes, not seconds — so
`code_build` starts a job and returns immediately rather than holding an MCP
call open until it times out. Progress is polled.

The sandbox is the safety story. Every job works inside its own directory under
`data/scratch/`, and `code_deliver` is the only way anything leaves. That tool
is high-risk and confirmation-gated, and it refuses to deliver into the Jarvis
source tree at all — self-modification belongs to mcp-selfdev, which has
protections this path would otherwise route around.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from jarvis_shared.claude_cli import ClaudeCLINotFound, resolve_cli
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .jobs import Job, JobRunner, check_destination, deliver, safe_name

app = Server("mcp-coder")
runner = JobRunner()
REPO = Path.cwd()


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="code_build",
            description=(
                "Build software from a description, in a sandbox.\n\n"
                "Starts a coding agent and returns straight away - runs take minutes, "
                "so poll code_jobs for progress rather than waiting.\n\n"
                "Describe the outcome, not the steps: what it should do, what it takes "
                "as input, and how you will run it. Nothing produced here touches a real "
                "directory until you deliver it."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Short job name, e.g. 'exif-renamer'."},
                    "task": {"type": "string", "description": "What to build, in full."},
                    "model": {
                        "type": "string",
                        "description": "Optional model override, e.g. 'opus' for harder work.",
                    },
                },
                "required": ["name", "task"],
            },
        ),
        Tool(
            name="code_jobs",
            description="Every coding job and its current status.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="code_result",
            description=(
                "What a job produced: the files it wrote and the tail of its output. "
                "Read this before delivering anything."
            ),
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="code_deliver",
            description=(
                "Copy a finished job's files out of the sandbox to a real directory.\n\n"
                "This is the only tool that writes outside the scratch area. It refuses "
                "to deliver into the Jarvis source tree, and refuses to overwrite a "
                "destination that already has files in it."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "dest": {"type": "string", "description": "Absolute destination directory."},
                },
                "required": ["name", "dest"],
            },
        ),
        Tool(
            name="code_cancel",
            description="Stop a running job.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
    ]


def _describe(job: Job) -> str:
    age = int((job.finished or time.time()) - job.started)
    line = f"{job.name}: {job.status} ({age}s)"
    if job.returncode not in (None, 0):
        line += f" exit={job.returncode}"
    return line


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "code_build":
        try:
            cli = resolve_cli()
        except ClaudeCLINotFound as exc:
            return [TextContent(type="text", text=str(exc))]

        job_name = safe_name(arguments["name"])
        existing = Job.load(job_name)
        if existing and runner.refresh(existing).status == "running":
            return [TextContent(type="text", text=f"{job_name} is already running.")]

        job = await asyncio.to_thread(
            runner.start, job_name, arguments["task"], cli, arguments.get("model")
        )
        return [
            TextContent(
                type="text",
                text=(
                    f"Started {job.name} in {job.directory}.\n"
                    "Coding runs take minutes - poll code_jobs, then read code_result "
                    "before delivering anything."
                ),
            )
        ]

    if name == "code_jobs":
        jobs = await asyncio.to_thread(runner.list_jobs)
        if not jobs:
            return [TextContent(type="text", text="(no coding jobs yet)")]
        return [TextContent(type="text", text="\n".join(_describe(j) for j in jobs))]

    if name == "code_result":
        job = Job.load(arguments["name"])
        if not job:
            return [TextContent(type="text", text=f"No job called {arguments['name']}.")]
        job = runner.refresh(job)
        files = job.artifacts()
        listing = "\n".join(f"  {f}" for f in files) if files else "  (nothing written)"
        return [
            TextContent(
                type="text",
                text=(
                    f"{_describe(job)}\n\nTask: {job.task}\n\n"
                    f"Files in {job.directory}:\n{listing}\n\n"
                    f"Output tail:\n{job.log_tail()}"
                ),
            )
        ]

    if name == "code_deliver":
        job = Job.load(arguments["name"])
        if not job:
            return [TextContent(type="text", text=f"No job called {arguments['name']}.")]
        job = runner.refresh(job)

        if job.status == "running":
            return [TextContent(type="text", text=f"{job.name} is still running.")]
        if job.status != "done":
            return [
                TextContent(
                    type="text",
                    text=f"{job.name} finished as '{job.status}' - not delivering a job that did not succeed.",
                )
            ]
        if not job.artifacts():
            return [TextContent(type="text", text=f"{job.name} produced no files.")]

        dest = Path(arguments["dest"]).expanduser()
        if problem := check_destination(dest, REPO):
            return [TextContent(type="text", text=f"REFUSED: {problem}")]

        try:
            written = await asyncio.to_thread(deliver, job, dest)
        except OSError as exc:
            return [TextContent(type="text", text=f"Delivery failed: {exc}")]
        return [
            TextContent(
                type="text",
                text=f"Delivered {len(job.artifacts())} file(s) from {job.name} to {written}.",
            )
        ]

    if name == "code_cancel":
        job = Job.load(arguments["name"])
        if not job:
            return [TextContent(type="text", text=f"No job called {arguments['name']}.")]
        stopped = await asyncio.to_thread(runner.cancel, job)
        return [
            TextContent(
                type="text",
                text=f"Cancelled {job.name}." if stopped else f"{job.name} was not running.",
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
