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
from .projects import ChemProjectStore
from .store import ChemicalStore

app = Server("mcp-chemicals")
DB = os.environ.get("JARVIS_CHEMICALS_DB", "data/chemicals.db")

_store: ChemicalStore | None = None
_projects: ChemProjectStore | None = None


def store() -> ChemicalStore:
    global _store
    if _store is None:
        _store = ChemicalStore(DB)
    return _store


def projects() -> ChemProjectStore:
    global _projects
    if _projects is None:
        _projects = ChemProjectStore(
            os.environ.get("JARVIS_CHEM_PROJECTS_DB", "data/chem-projects.db")
        )
    return _projects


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
            name="new_mix",
            description=(
                "Start a chemistry project - a working canvas of measured liquids.\n\n"
                "This is the bench before the procedure: put what a mix needs side by "
                "side and look at it. It becomes an ordered formulation with steps only "
                "when you send it to the lab."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "vessel": {"type": "string", "enum": ["beaker", "flask", "cylinder", "round"]},
                },
                "required": ["name"],
            },
        ),
        Tool(
            name="list_mixes",
            description="Every chemistry project, newest first.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="open_mix",
            description="Switch to a project by name or id, so later additions land in it.",
            inputSchema={
                "type": "object",
                "properties": {"mix": {"type": "string"}},
                "required": ["mix"],
            },
        ),
        Tool(
            name="add_to_mix",
            description=(
                "Put a measured liquid on the open project's canvas.\n\n"
                "Tops up the amount if it is already there. The project is re-checked "
                "for incompatibilities after every addition, so a bad pairing surfaces "
                "while you are still planning it."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "chemical": {"type": "string"},
                    "amount": {"type": "number"},
                    "unit": {"type": "string"},
                },
                "required": ["chemical", "amount"],
            },
        ),
        Tool(
            name="remove_from_mix",
            description="Take a liquid off the canvas.",
            inputSchema={
                "type": "object",
                "properties": {"chemical": {"type": "string"}},
                "required": ["chemical"],
            },
        ),
        Tool(
            name="show_mix",
            description=(
                "The open project: what is on the canvas, whether the shelf can cover "
                "it, and any safety warnings."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="clear_mix",
            description="Empty the open project's canvas.",
            inputSchema={"type": "object", "properties": {}},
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


async def _show_chemicals() -> None:
    """Bring the chemistry bench to the front. Never fatal if no console is up."""
    try:
        from jarvis_shared.console import navigate

        await navigate("chemicals")
    except Exception:  # noqa: BLE001
        pass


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

    if name == "new_mix":
        project = await asyncio.to_thread(
            projects().create, arguments["name"], arguments.get("vessel", "beaker")
        )
        await _show_chemicals()
        return [TextContent(type="text", text=f"Started {project['name']} on the chemistry bench.")]

    if name == "list_mixes":
        rows = await asyncio.to_thread(projects().list)
        if not rows:
            return [TextContent(type="text", text="No chemistry projects yet.")]
        body = "\n".join(f"  {r['name']} ({r['vessel']}): {r['count']} liquids" for r in rows)
        return [TextContent(type="text", text=body)]

    if name == "open_mix":
        wanted = str(arguments["mix"]).strip().lower()
        rows = await asyncio.to_thread(projects().list)
        match = next((r for r in rows if r["id"] == wanted or r["name"].lower() == wanted), None)
        if not match:
            return [TextContent(type="text", text=f"No project called {arguments['mix']}.")]
        projects().set_current(match["id"])
        await _show_chemicals()
        return [TextContent(type="text", text=f"Opened {match['name']}.")]

    if name == "add_to_mix":
        chemical = arguments["chemical"]
        row = await asyncio.to_thread(s.get, chemical)
        project = await asyncio.to_thread(
            projects().add_liquid,
            chemical,
            float(arguments["amount"]),
            arguments.get("unit") or (row["unit"] if row else "ml"),
            row["hazard"] if row else "",
        )
        warnings = await asyncio.to_thread(projects().warnings)
        await _show_chemicals()
        text = f"{project['name']} now has {len(project['liquids'])} liquid(s)."
        if warnings:
            text += "\n\nSAFETY:\n" + "\n".join(f"  {w}" for w in warnings)
        return [TextContent(type="text", text=text)]

    if name == "remove_from_mix":
        message = await asyncio.to_thread(projects().remove_liquid, arguments["chemical"])
        await _show_chemicals()
        return [TextContent(type="text", text=message)]

    if name == "clear_mix":
        return [TextContent(type="text", text=await asyncio.to_thread(projects().clear))]

    if name == "show_mix":
        project = await asyncio.to_thread(projects().current)
        await _show_chemicals()
        if not project["liquids"]:
            return [TextContent(type="text", text=f"{project['name']} is empty.")]

        lines = [f"{project['name']} ({project['vessel']})"]
        needed = []
        for entry in project["liquids"]:
            lines.append(
                f"  {entry['name']}: {entry['amount']:g} {entry['unit']} [{entry['hazard']}]"
            )
            needed.append((entry["name"], float(entry["amount"])))

        ok, short = await asyncio.to_thread(s.have, needed)
        if not ok:
            lines.append("")
            lines.append("Short on stock:")
            lines.extend(f"  {x}" for x in short)

        warnings = await asyncio.to_thread(projects().warnings)
        if warnings:
            lines.append("")
            lines.append("SAFETY:")
            lines.extend(f"  {w}" for w in warnings)
        return [TextContent(type="text", text="\n".join(lines))]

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
