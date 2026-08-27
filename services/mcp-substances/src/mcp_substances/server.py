"""mcp-substances — knowing what things are made of.

Two bodies of knowledge that behave differently, so they are fetched
differently.

Chemistry comes from PubChem: 119 million compounds, free, cited, cached
locally after the first question. Nothing here is remembered by the model —
an invented flash point is worse than an absent one.

Engineering materials are a curated table, because no free API covers steel
tempers, timber or filament, and the numbers a workshop needs are typical
values rather than lookups. That table is honest about what it is: it sizes a
design, it does not certify one.

The point of both is the same question: can this be built, and out of what.
"""

from __future__ import annotations

import asyncio

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from . import materials as M
from . import pubchem as P

app = Server("mcp-substances")


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="lookup_substance",
            description=(
                "What a chemical actually is: formula, weight, melting and boiling "
                "point, flash point, density, solubility, and its GHS hazards.\n\n"
                "Covers every compound in PubChem — about 119 million — by name, "
                "synonym or CAS number. Everything returned is cited; nothing is "
                "recalled from memory. Use this before handling or mixing anything."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Name, synonym or CAS number."},
                    "refresh": {"type": "boolean", "description": "Re-fetch instead of using the cache."},
                },
                "required": ["name"],
            },
        ),
        Tool(
            name="material_properties",
            description=(
                "Engineering data for a material: density, tensile and yield "
                "strength, stiffness, service temperature, workability, rough cost "
                "and how it joins.\n\n"
                "Metals, plastics, composites, woods, ceramics and glass. Typical "
                "values for sizing a design — not a substitute for a mill "
                "certificate on anything that carries a person."
            ),
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="choose_material",
            description=(
                "Pick the material for a job from its requirements.\n\n"
                "Give any combination of minimum strength, maximum density, "
                "service temperature and budget. 'prefer' decides the ordering "
                "when several qualify: strength, light, cheap, easy, hot or stiff."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "min_tensile": {"type": "number", "description": "MPa"},
                    "max_density": {"type": "number", "description": "kg/m³"},
                    "min_service_temp": {"type": "number", "description": "°C"},
                    "max_cost": {"type": "number", "description": "USD/kg"},
                    "family": {"type": "string", "description": "steel, aluminium, thermoplastic..."},
                    "prefer": {
                        "type": "string",
                        "enum": ["strength", "light", "cheap", "easy", "hot", "stiff"],
                    },
                },
            },
        ),
        Tool(
            name="can_they_be_joined",
            description=(
                "Whether two materials can be put together, and what goes wrong if "
                "they are. Catches galvanic pairs and the plastics nothing bonds to."
            ),
            inputSchema={
                "type": "object",
                "properties": {"first": {"type": "string"}, "second": {"type": "string"}},
                "required": ["first", "second"],
            },
        ),
        Tool(
            name="substances_known",
            description="What is in the local cache, and what the tools can reach.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "substances_known":
        return [TextContent(type="text", text="\n".join([
            f"Engineering materials on hand: {len(M.ALL)}",
            "  " + ", ".join(sorted({m.family for m in M.ALL})),
            "",
            f"Chemicals cached locally: {P.known_count()}",
            "  Any of PubChem's ~119 million compounds can be fetched by name, "
            "synonym or CAS, and is cached after the first look.",
        ]))]

    if name == "lookup_substance":
        try:
            substance = await asyncio.to_thread(
                P.lookup, str(arguments["name"]), refresh=bool(arguments.get("refresh"))
            )
        except P.NotFound as exc:
            return [TextContent(type="text", text=f"NOT FOUND: {exc}")]
        except Exception as exc:  # noqa: BLE001
            return [TextContent(
                type="text",
                text=(
                    f"Could not reach PubChem ({exc.__class__.__name__}). Anything "
                    "already looked up is still available offline."
                ),
            )]
        return [TextContent(type="text", text=P.describe(substance))]

    if name == "material_properties":
        found = M.find(str(arguments["name"]))
        if found is None:
            close = M.search(str(arguments["name"]))
            hint = ("\n\nCloser matches: " + ", ".join(m.name for m in close[:6])) if close else ""
            return [TextContent(
                type="text",
                text=(
                    f"No engineering data for {arguments['name']!r}.{hint}\n"
                    "If it is a chemical rather than a material, try lookup_substance."
                ),
            )]
        return [TextContent(type="text", text=M.describe(found))]

    if name == "choose_material":
        picks = M.choose(
            min_tensile=float(arguments.get("min_tensile") or 0),
            max_density=float(arguments.get("max_density") or 0),
            min_service_temp=float(arguments.get("min_service_temp") or 0),
            max_cost=float(arguments.get("max_cost") or 0),
            family=str(arguments.get("family") or ""),
            prefer=str(arguments.get("prefer") or "strength"),
        )
        if not picks:
            return [TextContent(
                type="text",
                text=(
                    "Nothing meets all of that. Relax whichever constraint matters "
                    "least — usually cost or density."
                ),
            )]
        lines = [f"{len(picks)} material(s) qualify, best first:", ""]
        for m in picks[:8]:
            lines.append(
                f"  {m.name:<26}{m.tensile:>5.0f} MPa  {m.density:>5.0f} kg/m³  "
                f"to {m.max_service:>4.0f}°C  ${m.cost:.2f}/kg"
            )
        lines.extend(["", M.describe(picks[0])])
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "can_they_be_joined":
        first, second = str(arguments["first"]), str(arguments["second"])
        warning = M.joining_warning(first, second)
        a, b = M.find(first), M.find(second)
        lines = []
        if warning:
            lines.append(f"CAREFUL: {first} and {second} — {warning}")
        else:
            lines.append(f"No known problem joining {first} to {second}.")
        for m in (a, b):
            if m:
                lines.append(f"  {m.name:<26}joins by: {m.joins}")
        if a and b and abs(a.thermal_limit - b.thermal_limit) > 400:
            lines.append(
                "  Their working temperatures are far apart, so anything thermal "
                "will damage one before it touches the other."
            )
        return [TextContent(type="text", text="\n".join(lines))]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
