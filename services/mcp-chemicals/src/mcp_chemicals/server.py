"""mcp-chemicals — what is on the shelf, and what must not touch what.

The workshop equivalent for wet chemistry. It answers the same question the
materials registry answers for parts: can I make this with what I have. It also
answers one the parts bin never has to - whether two of the things you own
should be allowed anywhere near each other.

Hazard classification happens on the way in rather than on request, so a
substance added carelessly is still classified. Unknown substances report as
unknown; that is information, not an all-clear.
"""

from __future__ import annotations

import asyncio
import os

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .hazards import ALL_CLASSES, check_mixture, classify, storage_advice
from .store import ChemicalStore

app = Server("mcp-chemicals")
DB = os.environ.get("JARVIS_CHEMICALS_DB", "data/chemicals.db")

_store: ChemicalStore | None = None


def store() -> ChemicalStore:
    global _store
    if _store is None:
        _store = ChemicalStore(DB)
    return _store


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="add_chemical",
            description=(
                "Put a substance on the shelf, or top up one already there.\n\n"
                "Give the concentration whenever it matters - 3% and 30% hydrogen "
                "peroxide are different substances in practice. Hazard class is worked "
                "out from the name if you do not supply one."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "e.g. 'hydrogen peroxide'."},
                    "quantity": {"type": "number"},
                    "unit": {"type": "string", "description": "ml, l, g, kg. Default ml."},
                    "formula": {"type": "string", "description": "e.g. H2O2."},
                    "cas": {"type": "string", "description": "CAS number if known."},
                    "concentration": {"type": "string", "description": "e.g. '30%', '1M'."},
                    "hazard": {"type": "string", "enum": list(ALL_CLASSES)},
                    "location": {"type": "string", "description": "Where it is stored."},
                    "notes": {"type": "string"},
                },
                "required": ["name", "quantity"],
            },
        ),
        Tool(
            name="list_chemicals",
            description="Everything on the shelf, with quantities, hazard class and storage advice.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="find_chemical",
            description="Search the shelf by name, formula or CAS number.",
            inputSchema={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        ),
        Tool(
            name="use_chemical",
            description=(
                "Record that some was consumed. Refuses rather than letting stock go "
                "negative, so the shelf stays honest."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "amount": {"type": "number"},
                    "reason": {"type": "string"},
                },
                "required": ["name", "amount"],
            },
        ),
        Tool(
            name="remove_chemical",
            description="Take a substance off the shelf entirely.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="check_compatibility",
            description=(
                "Check whether a set of substances can safely be combined or stored "
                "together.\n\n"
                "Run this before any formulation. It catches the standard serious ones - "
                "bleach with ammonia, bleach with acid, oxidiser with fuel, acid on "
                "cyanide - and reports anything it has no data for rather than staying "
                "silent, because silence would read as approval."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "names": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["names"],
            },
        ),
        Tool(
            name="chemical_history",
            description="Recent movements of one substance: what was added or used, and when.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
    ]


def _line(item: dict) -> str:
    bits = [f"{item['name']}: {item['quantity']:g} {item['unit']}"]
    if item.get("concentration"):
        bits.append(f"({item['concentration']})")
    bits.append(f"[{item['hazard']}]")
    if item.get("location"):
        bits.append(f"@ {item['location']}")
    return "  " + " ".join(bits)


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    s = store()

    if name == "add_chemical":
        item = await asyncio.to_thread(
            s.add,
            arguments["name"],
            float(arguments["quantity"]),
            arguments.get("unit", "ml"),
            arguments.get("formula", ""),
            arguments.get("cas", ""),
            arguments.get("concentration", ""),
            arguments.get("hazard", ""),
            arguments.get("location", ""),
            arguments.get("notes", ""),
        )
        return [
            TextContent(
                type="text",
                text=(
                    f"{item['name']}: now {item['quantity']:g} {item['unit']} "
                    f"[{item['hazard']}]\n{storage_advice(item['hazard'])}"
                ),
            )
        ]

    if name == "list_chemicals":
        items = await asyncio.to_thread(s.list_all)
        if not items:
            return [TextContent(type="text", text="The shelf is empty.")]
        body = "\n".join(_line(i) for i in items)
        return [TextContent(type="text", text=f"{len(items)} substances:\n{body}")]

    if name == "find_chemical":
        items = await asyncio.to_thread(s.find, arguments["query"])
        if not items:
            return [TextContent(type="text", text=f"Nothing matching {arguments['query']!r}.")]
        return [TextContent(type="text", text="\n".join(_line(i) for i in items))]

    if name == "use_chemical":
        ok, message = await asyncio.to_thread(
            s.use, arguments["name"], float(arguments["amount"]), arguments.get("reason", "used")
        )
        return [TextContent(type="text", text=message if ok else f"REFUSED: {message}")]

    if name == "remove_chemical":
        gone = await asyncio.to_thread(s.remove, arguments["name"])
        return [
            TextContent(
                type="text",
                text=f"removed {arguments['name']}" if gone else f"no {arguments['name']} on the shelf",
            )
        ]

    if name == "check_compatibility":
        names = list(arguments["names"])
        pairs: list[tuple[str, str]] = []
        for n in names:
            row = await asyncio.to_thread(s.get, n)
            pairs.append((n, row["hazard"] if row else classify(n)))

        warnings = check_mixture(pairs)
        classes = "\n".join(f"  {n}: {h}" for n, h in pairs)
        if not warnings:
            return [
                TextContent(
                    type="text",
                    text=(
                        f"No known incompatibilities between:\n{classes}\n\n"
                        "This covers the documented pairs only - it is not a substitute "
                        "for the safety data sheet."
                    ),
                )
            ]
        return [
            TextContent(
                type="text",
                text=f"Hazard classes:\n{classes}\n\n" + "\n".join(warnings),
            )
        ]

    if name == "chemical_history":
        rows = await asyncio.to_thread(s.movements, arguments["name"])
        if not rows:
            return [TextContent(type="text", text=f"No movements recorded for {arguments['name']}.")]
        body = "\n".join(
            f"  {r['ts'][:19]}  {r['delta']:+g}  {r['reason'] or ''}" for r in rows
        )
        return [TextContent(type="text", text=body)]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
