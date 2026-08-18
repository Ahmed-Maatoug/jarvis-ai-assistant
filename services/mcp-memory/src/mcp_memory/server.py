"""mcp-memory — the facts Jarvis keeps about you between sessions."""

from __future__ import annotations

import asyncio
import json
import os

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .store import MemoryStore

app = Server("mcp-memory")
store = MemoryStore(os.environ.get("JARVIS_MEMORY_DB", "data/memory.db"))


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="remember",
            description=(
                "Store a durable fact about the user that should survive across all future "
                "conversations. Use short snake_case keys, e.g. 'user_name', 'timezone', "
                "'preferred_language'. Calling this again with the same key overwrites it. "
                "Use this whenever the user tells you something about themselves worth keeping."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "snake_case identifier, e.g. user_name"},
                    "value": {"type": "string", "description": "The value to store."},
                    "category": {
                        "type": "string",
                        "description": "Optional grouping: identity, preference, project, system.",
                    },
                },
                "required": ["key", "value"],
            },
        ),
        Tool(
            name="recall",
            description=(
                "Look up stored facts. Omit 'key' to get everything Jarvis knows about the user."
            ),
            inputSchema={
                "type": "object",
                "properties": {"key": {"type": "string", "description": "Optional exact key."}},
            },
        ),
        Tool(
            name="search_memory",
            description="Find stored facts whose key or value contains a term.",
            inputSchema={
                "type": "object",
                "properties": {"term": {"type": "string"}},
                "required": ["term"],
            },
        ),
        Tool(
            name="forget",
            description="Permanently delete a stored fact by key.",
            inputSchema={
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
            },
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "remember":
        result = store.remember(
            arguments["key"], arguments["value"], arguments.get("category", "general")
        )
    elif name == "recall":
        facts = store.recall(arguments.get("key"))
        result = json.dumps(facts, ensure_ascii=False, indent=2) if facts else "(nothing stored)"
    elif name == "search_memory":
        facts = store.search(arguments["term"])
        result = json.dumps(facts, ensure_ascii=False, indent=2) if facts else "(no matches)"
    elif name == "forget":
        result = store.forget(arguments["key"])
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
