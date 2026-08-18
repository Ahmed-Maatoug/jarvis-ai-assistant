"""mcp-tasks — work Jarvis goes away and does, then reports back on.

Some requests shouldn't be answered in a conversational turn: "research X and
summarise it", "write me a script that does Y". Holding the voice channel open
for two minutes while that happens makes Jarvis feel stuck.

So the task is handed to a separate agent process with a longer leash, the
caller gets an id immediately, and jarvis-core announces the outcome when it
lands. That is the difference between an assistant that answers and one that
gets on with things.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import uuid
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .store import TaskStore

app = Server("mcp-tasks")
store = TaskStore(os.environ.get("JARVIS_TASKS_DB", "data/tasks.db"))

# How long a single background task may run before it is abandoned.
TASK_TIMEOUT_S = int(os.environ.get("JARVIS_TASK_TIMEOUT", "900"))
MAX_CONCURRENT = 3

_running: dict[str, asyncio.Task] = {}
_slots = asyncio.Semaphore(MAX_CONCURRENT)


def _resolve_cli() -> str | None:
    """Prefer the native binary; the .CMD shim mangles multi-line arguments."""
    found = shutil.which("claude")
    if not found:
        return None
    native = Path(found).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    return str(native) if native.exists() else found


AGENT_PROMPT = """You are Jarvis working on a delegated task, on your own, with no one watching.

Task: {description}

Work until it is genuinely finished. Use your tools. If something blocks you,
try another approach before giving up.

Finish with a short spoken-style summary of what you did and what the outcome
was — two or three sentences, no markdown, no bullet points. It will be read
aloud to the user, who has not seen any of your work."""


async def _run_task(task_id: str, description: str) -> None:
    async with _slots:
        cli = _resolve_cli()
        if not cli:
            store.set_status(task_id, "failed", error="claude CLI not found")
            return

        store.set_status(task_id, "running")
        mcp_config = Path("data/mcp-servers.json")
        argv = [
            cli, "-p", AGENT_PROMPT.format(description=description),
            "--output-format", "json",
            "--model", os.environ.get("JARVIS_TASK_MODEL", "sonnet"),
            "--max-turns", "40",
            "--permission-mode", "acceptEdits",
            "--disable-slash-commands",
            "--setting-sources", "",
            "--no-session-persistence",
        ]
        # Give the agent the same tools Jarvis has, minus the ability to spawn
        # more background tasks — that recursion has no natural floor.
        if mcp_config.exists():
            argv += ["--mcp-config", str(mcp_config.resolve()), "--strict-mcp-config",
                     "--allowedTools", "mcp__pc-control", "mcp__memory"]
        argv += ["--disallowedTools", "mcp__tasks"]

        env = dict(os.environ)
        env.pop("ANTHROPIC_API_KEY", None)

        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                limit=32 * 1024 * 1024,
            )
            try:
                out, err = await asyncio.wait_for(proc.communicate(), timeout=TASK_TIMEOUT_S)
            except asyncio.TimeoutError:
                proc.kill()
                store.set_status(task_id, "failed", error=f"timed out after {TASK_TIMEOUT_S}s")
                return

            if proc.returncode != 0:
                detail = err.decode("utf-8", "replace").strip()[-400:]
                store.set_status(task_id, "failed", error=detail or f"exit {proc.returncode}")
                return

            summary = ""
            try:
                payload = json.loads(out.decode("utf-8", "replace"))
                summary = (payload.get("result") or "").strip()
                if payload.get("is_error"):
                    store.set_status(task_id, "failed", error=summary[:500])
                    return
            except json.JSONDecodeError:
                summary = out.decode("utf-8", "replace").strip()[:2000]

            store.set_status(task_id, "done", result=summary or "Finished, but produced no summary.")
        except Exception as exc:  # noqa: BLE001
            store.set_status(task_id, "failed", error=str(exc)[:400])
        finally:
            _running.pop(task_id, None)


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="start_task",
            description=(
                "Hand a long-running job to a background agent and return immediately. "
                "Use this whenever the work would take more than about thirty seconds — "
                "research, writing or fixing code, multi-step file work, anything with "
                "many steps. The user is told the outcome automatically when it finishes, "
                "so do not promise to check back yourself. Tell them you've started it "
                "and move on."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "description": {
                        "type": "string",
                        "description": "The full task, written so an agent with no other context can do it.",
                    },
                    "title": {"type": "string", "description": "Short label, a few words."},
                },
                "required": ["description"],
            },
        ),
        Tool(
            name="check_task",
            description="Get the status and result of one background task by id.",
            inputSchema={
                "type": "object",
                "properties": {"task_id": {"type": "string"}},
                "required": ["task_id"],
            },
        ),
        Tool(
            name="list_tasks",
            description="List recent background tasks and their status.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "start_task":
        description = arguments["description"]
        title = arguments.get("title") or description[:60]
        task_id = uuid.uuid4().hex[:8]
        store.create(task_id, title, description)
        _running[task_id] = asyncio.create_task(_run_task(task_id, description))
        result = (
            f"Started background task {task_id} ({title}). "
            "The user will be told automatically when it finishes."
        )
    elif name == "check_task":
        task = store.get(arguments["task_id"])
        result = json.dumps(task, ensure_ascii=False, indent=2) if task else "no such task"
    elif name == "list_tasks":
        tasks = store.list()
        result = json.dumps(tasks, ensure_ascii=False, indent=2) if tasks else "(no tasks yet)"
    else:
        result = f"[unknown tool: {name}]"
    return [TextContent(type="text", text=result)]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
