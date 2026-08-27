"""mcp-workshop — Jarvis's hands on the build canvas.

Everything you can do by dragging, he can do by being asked. Same store, so a
part he adds appears under your cursor and a part you drag in is one he can
reason about.
"""

from __future__ import annotations

import asyncio
import json
import os

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .store import ProjectStore

app = Server("mcp-workshop")
store = ProjectStore(os.environ.get("JARVIS_PROJECTS_DB", "data/projects.db"))


def _materials():
    from mcp_materials.store import MaterialStore

    return MaterialStore(os.environ.get("JARVIS_MATERIALS_DB", "data/materials.db"))


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="add_to_build",
            description=(
                "Put a part onto the workshop canvas of the open project. Use this "
                "whenever the user asks you to add something to what they're building. "
                "The part appears immediately on their screen."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "quantity": {"type": "number"},
                    "unit": {"type": "string"},
                },
                "required": ["name", "quantity"],
            },
        ),
        Tool(
            name="remove_from_build",
            description="Take a part off the canvas of the open project.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="show_build",
            description=(
                "What is currently on the canvas, and whether stock covers it. "
                "Read this before advising on a build so you describe what is really "
                "there rather than what you assume."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="arrange_build",
            description="Tidy the canvas into a neat grid.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="new_project",
            description="Start a new build project and switch to it.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="list_projects",
            description="All saved build projects.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="open_project",
            description="Switch to a saved project by id or exact name.",
            inputSchema={
                "type": "object",
                "properties": {"project": {"type": "string"}},
                "required": ["project"],
            },
        ),
        Tool(
            name="rename_project",
            description="Rename the open project.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="delete_project",
            description="Delete a saved project by id or exact name. Cannot be undone.",
            inputSchema={
                "type": "object",
                "properties": {"project": {"type": "string"}},
                "required": ["project"],
            },
        ),
        Tool(
            name="plan_build",
            description=(
                "Turn a project idea into a stocked, costed build in one step.\n\n"
                "Work out the full bill of materials yourself first, then look up a "
                "realistic unit price for each part (use web search — prices matter and "
                "you should not guess). Then call this once with every part.\n\n"
                "It creates the project, adds any material not already in the workshop "
                "under the right category, records prices, places everything on the "
                "canvas, and reports the total cost and what is missing from stock.\n\n"
                "Categories: fasteners, electronics, metal, wood, printed, general."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "project": {"type": "string", "description": "Name for the build."},
                    "parts": {
                        "type": "array",
                        "description": "Every part the build needs.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "quantity": {"type": "number"},
                                "unit": {"type": "string"},
                                "category": {"type": "string"},
                                "unit_price": {
                                    "type": "number",
                                    "description": "Approximate price per unit, in USD.",
                                },
                                "notes": {"type": "string", "description": "Why it's needed."},
                            },
                            "required": ["name", "quantity"],
                        },
                    },
                },
                "required": ["project", "parts"],
            },
        ),
        Tool(
            name="review_build",
            description=(
                "Check whether the current build will actually work: whether the "
                "materials suit the job, and whether any two of them can be put "
                "together.\n\n"
                "Materials are read from the part names, so 'aluminium bracket' and "
                "'PLA housing' are understood. Give service_temp or load_kg when the "
                "build has to survive something specific.\n\n"
                "Reports what it noticed; it does not refuse a design."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "service_temp": {"type": "number", "description": "°C the build runs at."},
                    "load_kg": {"type": "number", "description": "kg it has to carry."},
                },
            },
        ),
        Tool(
            name="set_stock",
            description=(
                "Set how much of a material the user actually has, replacing the current "
                "figure. Use when they say 'I have 12 left' or 'set the bolts to 40'. "
                "For consuming stock during a build, prefer use_material instead."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "quantity": {"type": "number"},
                    "unit": {"type": "string"},
                },
                "required": ["name", "quantity"],
            },
        ),
    ]


def _resolve(ref: str) -> str | None:
    ref = ref.strip()
    for p in store.list():
        if p["id"] == ref or p["name"].lower() == ref.lower():
            return p["id"]
    return None


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "add_to_build":
        result = store.add_part(
            arguments["name"], float(arguments["quantity"]), arguments.get("unit", "pcs")
        )
    elif name == "remove_from_build":
        result = store.remove_part(arguments["name"])
    elif name == "show_build":
        proj = store.current()
        needs: dict[str, float] = {}
        for p in proj.get("parts", []):
            needs[p["name"]] = needs.get(p["name"], 0) + float(p.get("qty", 0))
        verdict = _materials().can_build(needs) if needs else {"can_build": True, "missing": []}
        result = json.dumps(
            {"project": proj.get("name"), "parts": proj.get("parts", []), **verdict},
            ensure_ascii=False,
            indent=2,
        )
    elif name == "arrange_build":
        result = store.arrange()
    elif name == "new_project":
        proj = store.create(arguments["name"])
        result = f"created and opened {proj['name']!r}"
    elif name == "list_projects":
        items = store.list()
        result = json.dumps(items, ensure_ascii=False, indent=2) if items else "(no projects yet)"
    elif name == "open_project":
        pid = _resolve(arguments["project"])
        if not pid:
            result = f"no project matching {arguments['project']!r}"
        else:
            store.set_current(pid)
            result = f"opened {store.current().get('name')!r}"
    elif name == "rename_project":
        proj = store.current()
        store.rename(proj["id"], arguments["name"])
        result = f"renamed to {arguments['name']!r}"
    elif name == "delete_project":
        pid = _resolve(arguments["project"])
        result = store.delete(pid) if pid else f"no project matching {arguments['project']!r}"
    elif name == "plan_build":
        mats = _materials()
        known = {m["name"].lower(): m for m in mats.list()}
        proj = store.create(arguments["project"])
        created: list[str] = []
        parts_out: list[dict] = []
        total = 0.0

        for spec in arguments.get("parts", []):
            pname = str(spec.get("name", "")).strip()
            if not pname:
                continue
            qty = float(spec.get("quantity") or 0)
            unit = spec.get("unit") or "pcs"
            price = float(spec.get("unit_price") or 0)
            total += price * qty

            if pname.lower() not in known:
                # Register it at zero: the workshop now knows the part exists,
                # and the shortfall readout turns it into a shopping list.
                mats.add(
                    pname, 0, unit,
                    spec.get("category") or "general",
                    notes=spec.get("notes"),
                    unit_price=price or None,
                )
                created.append(pname)
            elif price:
                mats.add(pname, 0, unit, known[pname.lower()]["category"], unit_price=price)

            store.add_part(pname, qty, unit)
            parts_out.append({"name": pname, "quantity": qty, "unit": unit, "unit_price": price})

        needs: dict[str, float] = {}
        for p in parts_out:
            needs[p["name"]] = needs.get(p["name"], 0) + p["quantity"]
        verdict = mats.can_build(needs)

        result = json.dumps(
            {
                "project": proj["name"],
                "parts": len(parts_out),
                "new_materials": created,
                "estimated_cost_usd": round(total, 2),
                "missing": verdict["missing"],
            },
            ensure_ascii=False,
            indent=2,
        )
    elif name == "set_stock":
        mats = _materials()
        target = float(arguments["quantity"])
        current = mats.recall_quantity(arguments["name"]) if hasattr(mats, "recall_quantity") else None
        if current is None:
            existing = [m for m in mats.list() if m["name"].lower() == arguments["name"].strip().lower()]
            current = existing[0]["quantity"] if existing else None
        if current is None:
            result = mats.add(arguments["name"], target, arguments.get("unit", "pcs"))
        else:
            # add() adds to stock, so shift by the difference to reach the target.
            result = mats.add(arguments["name"], target - current, arguments.get("unit", "pcs"))
    elif name == "review_build":
        from .review import render, review, suggest

        parts = _store().current().get("parts", [])
        if not parts:
            result = "Nothing on the bench to review. Add parts first."
        else:
            service_temp = float(arguments.get("service_temp") or 0)
            load_kg = float(arguments.get("load_kg") or 0)
            found = review(parts, service_temp=service_temp, load_kg=load_kg)
            result = render(found, service_temp=service_temp, load_kg=load_kg)

            # Naming a problem without an alternative leaves the user where
            # they started, so each one comes with somewhere to go.
            if found.problems:
                lines = [result, "", "Alternatives:"]
                offered: set[str] = set()
                for finding in found.problems:
                    material = found.identified.get(finding.part, "")
                    if not material or material in offered:
                        continue
                    offered.add(material)
                    options = suggest(material, service_temp=service_temp)
                    if options:
                        lines.append(
                            f"  instead of {material}: "
                            + ", ".join(o.name for o in options[:3])
                        )
                if len(lines) > 3:
                    result = "\n".join(lines)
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
