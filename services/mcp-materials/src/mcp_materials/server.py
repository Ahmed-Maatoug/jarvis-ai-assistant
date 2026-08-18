"""mcp-materials — what you have to build with.

Jarvis can only guide a build if it knows what's actually on your shelf. This is
the inventory the build surface and the assembly guide both read from.
"""

from __future__ import annotations

import asyncio
import json
import os

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .store import MaterialStore

app = Server("mcp-materials")
store = MaterialStore(os.environ.get("JARVIS_MATERIALS_DB", "data/materials.db"))


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="add_material",
            description=(
                "Record a material the user has, or restock one they already have. "
                "Calling this for an existing material adds to its quantity."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "e.g. 'M3 bolts', '22awg wire'"},
                    "quantity": {"type": "number"},
                    "unit": {"type": "string", "description": "pcs, m, cm, g, kg, ml, sheets…"},
                    "category": {"type": "string", "description": "e.g. fasteners, electronics, wood"},
                    "location": {"type": "string", "description": "Where it's kept."},
                    "notes": {"type": "string"},
                },
                "required": ["name", "quantity"],
            },
        ),
        Tool(
            name="use_material",
            description=(
                "Deduct material that has been used in a build. Refuses and reports the "
                "shortfall if there isn't enough."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "quantity": {"type": "number"},
                    "reason": {"type": "string", "description": "What it went into."},
                },
                "required": ["name", "quantity"],
            },
        ),
        Tool(
            name="list_materials",
            description="List everything in stock, optionally filtered to one category.",
            inputSchema={
                "type": "object",
                "properties": {"category": {"type": "string"}},
            },
        ),
        Tool(
            name="find_material",
            description="Search stock by name, note or category.",
            inputSchema={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        ),
        Tool(
            name="can_build",
            description=(
                "Check a bill of materials against stock before starting a build. "
                "Pass the required quantities keyed by material name; returns exactly "
                "what is missing and by how much."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "needs": {
                        "type": "object",
                        "description": 'Material name to quantity, e.g. {"M3 bolts": 8, "22awg wire": 1.5}',
                        "additionalProperties": {"type": "number"},
                    }
                },
                "required": ["needs"],
            },
        ),
        Tool(
            name="remove_material",
            description="Delete a material from the inventory entirely.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
    ]


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "add_material":
        result = store.add(
            arguments["name"],
            float(arguments["quantity"]),
            arguments.get("unit", "pcs"),
            arguments.get("category", "general"),
            arguments.get("location"),
            arguments.get("notes"),
        )
    elif name == "use_material":
        result = store.consume(
            arguments["name"], float(arguments["quantity"]), arguments.get("reason", "used")
        )
    elif name == "list_materials":
        items = store.list(arguments.get("category"))
        result = _dump(items) if items else "(nothing in stock yet)"
    elif name == "find_material":
        items = store.find(arguments["query"])
        result = _dump(items) if items else "(no match)"
    elif name == "can_build":
        needs = {k: float(v) for k, v in (arguments.get("needs") or {}).items()}
        result = _dump(store.can_build(needs))
    elif name == "remove_material":
        result = store.remove(arguments["name"])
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
