"""mcp-filesystem — reading and organising files, inside a fence.

Scoped to Documents, Downloads and the Jarvis directory. Every path a caller
supplies goes through one resolver that refuses anything landing outside those
roots, so traversals, symlinks and absolute paths elsewhere all fail the same
way rather than each needing its own guard.

Deleting is deliberately absent. Moving a file to a folder is recoverable and
covers what "tidy my downloads" actually means; deleting is not, and an
assistant that can quietly remove files is a much larger promise than one that
can sort them.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .roots import OutsideRoots, default_roots, describe, human, resolve

app = Server("mcp-filesystem")

MAX_READ = 120_000       # characters; beyond this a file is summarised, not dumped
MAX_LISTING = 400


@app.list_tools()
async def list_tools() -> list[Tool]:
    roots = ", ".join(str(r) for r in default_roots())
    return [
        Tool(
            name="list_files",
            description=(
                f"What is in a folder. Scoped to: {roots}\n\n"
                "Sorted newest first, which is almost always what someone means "
                "when they ask what is in their downloads."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Folder. Defaults to Documents."},
                    "pattern": {"type": "string", "description": "Optional glob, e.g. '*.pdf'."},
                },
            },
        ),
        Tool(
            name="read_file",
            description=(
                "Read a text file. Long files are truncated rather than flooding "
                "the conversation; ask for a specific range if you need more."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer"},
                    "lines": {"type": "integer", "description": "How many lines from start_line."},
                },
                "required": ["path"],
            },
        ),
        Tool(
            name="write_file",
            description=(
                "Write a text file, creating parent folders as needed.\n\n"
                "Refuses to overwrite silently - pass overwrite true when you mean "
                "to replace something that already exists."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "overwrite": {"type": "boolean"},
                },
                "required": ["path", "content"],
            },
        ),
        Tool(
            name="move_file",
            description=(
                "Move or rename a file. Creates the destination folder if needed.\n\n"
                "This is how tidying happens: moving is recoverable, so it is the "
                "operation offered rather than deleting."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "destination": {"type": "string", "description": "File path or folder."},
                },
                "required": ["source", "destination"],
            },
        ),
        Tool(
            name="find_files",
            description=(
                "Search for files by name across the allowed roots. Use when you "
                "know roughly what something is called but not where it is."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "description": "Default 40."},
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="file_info",
            description="Size, kind and modification time of one path, plus the allowed roots.",
            inputSchema={
                "type": "object",
                "properties": {"path": {"type": "string"}},
            },
        ),
    ]


def _listing(folder: Path, pattern: str | None) -> str:
    entries = sorted(
        folder.glob(pattern) if pattern else folder.iterdir(),
        key=lambda p: -(p.stat().st_mtime if p.exists() else 0),
    )[:MAX_LISTING]
    if not entries:
        return f"{folder} is empty" + (f" (no match for {pattern})" if pattern else "")

    rows = []
    for entry in entries:
        info = describe(entry)
        mark = "/" if info["kind"] == "dir" else " "
        size = "" if info["kind"] == "dir" else f"  {human(info['bytes'])}"
        rows.append(f"  {info['name']}{mark}{size}")
    return f"{folder} — {len(entries)} item(s):\n" + "\n".join(rows)


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    try:
        if name == "list_files":
            folder = resolve(arguments.get("path") or ".", must_exist=True)
            if not folder.is_dir():
                return [TextContent(type="text", text=f"{folder} is a file, not a folder")]
            body = await asyncio.to_thread(_listing, folder, arguments.get("pattern"))
            return [TextContent(type="text", text=body)]

        if name == "read_file":
            path = resolve(arguments["path"], must_exist=True)
            if path.is_dir():
                return [TextContent(type="text", text=f"{path} is a folder")]

            text = await asyncio.to_thread(
                path.read_text, encoding="utf-8", errors="replace"
            )
            start = int(arguments.get("start_line", 0))
            count = arguments.get("lines")
            if start or count:
                lines = text.splitlines()
                end = start + int(count) if count else len(lines)
                text = "\n".join(lines[start:end])

            if len(text) > MAX_READ:
                text = text[:MAX_READ] + f"\n\n[truncated at {MAX_READ} characters]"
            return [TextContent(type="text", text=text or "(empty file)")]

        if name == "write_file":
            path = resolve(arguments["path"])
            if path.exists() and not arguments.get("overwrite"):
                return [
                    TextContent(
                        type="text",
                        text=f"{path} already exists. Pass overwrite true to replace it.",
                    )
                ]
            path.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(path.write_text, arguments["content"], encoding="utf-8")
            return [TextContent(type="text", text=f"wrote {human(path.stat().st_size)} to {path}")]

        if name == "move_file":
            source = resolve(arguments["source"], must_exist=True)
            target = resolve(arguments["destination"])
            # A folder destination means "put it in here", which is what a
            # person means by "move these into Invoices".
            if target.is_dir():
                target = target / source.name
            if target.exists():
                return [TextContent(type="text", text=f"{target} already exists; not overwriting")]
            target.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.move, str(source), str(target))
            return [TextContent(type="text", text=f"moved {source.name} -> {target}")]

        if name == "find_files":
            needle = str(arguments["query"]).lower()
            limit = int(arguments.get("limit", 40))

            def search() -> list[Path]:
                hits: list[Path] = []
                for root in default_roots():
                    if not root.is_dir():
                        continue
                    for path in root.rglob("*"):
                        if len(hits) >= limit:
                            return hits
                        if path.is_file() and needle in path.name.lower():
                            hits.append(path)
                return hits

            found = await asyncio.to_thread(search)
            if not found:
                return [TextContent(type="text", text=f"nothing matching {arguments['query']!r}")]
            body = "\n".join(f"  {p}  {human(p.stat().st_size)}" for p in found)
            return [TextContent(type="text", text=f"{len(found)} match(es):\n{body}")]

        if name == "file_info":
            roots = "\n".join(f"  {r}" for r in default_roots())
            if not arguments.get("path"):
                return [TextContent(type="text", text=f"Allowed roots:\n{roots}")]
            path = resolve(arguments["path"], must_exist=True)
            info = describe(path)
            return [
                TextContent(
                    type="text",
                    text=(
                        f"{path}\n  kind: {info['kind']}\n"
                        f"  size: {human(info.get('bytes', 0))}\n\nAllowed roots:\n{roots}"
                    ),
                )
            ]

    except OutsideRoots as exc:
        return [TextContent(type="text", text=f"REFUSED: {exc}")]
    except FileNotFoundError as exc:
        return [TextContent(type="text", text=str(exc))]
    except OSError as exc:
        return [TextContent(type="text", text=f"failed: {exc}")]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
