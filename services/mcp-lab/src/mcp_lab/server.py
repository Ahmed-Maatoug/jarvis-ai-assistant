"""mcp-lab — the bench. Formulations, checked before they are mixed.

What mcp-assembly is to parts, this is to liquids: an ordered recipe that
produces one result, shown on a bench you can watch rather than described in a
paragraph.

The difference is that a wrong assembly wastes filament and a wrong
formulation can hurt you, so safety is not an optional extra step. Every
formulation is checked against the incompatibility rules whenever it changes,
and `make` refuses outright on a danger-level warning rather than asking
whether you are sure. Some things should not be one confirmation away.
"""

from __future__ import annotations

import asyncio
import os

from jarvis_shared.console import navigate
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool
from mcp_chemicals.hazards import check_mixture, classify
from mcp_chemicals.store import ChemicalStore

from .formulations import ACTIONS, Formulation, Step, colour_for, safe_name, unused_name
from .reactions import predict

app = Server("mcp-lab")
DB = os.environ.get("JARVIS_CHEMICALS_DB", "data/chemicals.db")

# Order to build a mixture in. Solvent first, then things that merely react,
# then the aggressive ones last — adding an oxidiser to a large volume of
# solvent is a very different event from adding solvent to neat oxidiser.
_ADD_ORDER = {
    "inert": 0,
    "base": 2,
    "acid": 2,
    "toxic": 3,
    "corrosive": 3,
    "peroxide": 4,
    "oxidiser": 4,
    "water_reactive": 5,
    "flammable": 1,
    "unknown": 3,
}

_store: ChemicalStore | None = None


def store() -> ChemicalStore:
    global _store
    if _store is None:
        _store = ChemicalStore(DB)
    return _store


def _hazard_of(name: str) -> str:
    row = store().get(name)
    return row["hazard"] if row else classify(name)


def _rescan(form: Formulation) -> Formulation:
    """Re-run the safety check. Called on every change, never on request only."""
    form.warnings = check_mixture([(c, _hazard_of(c)) for c in form.chemicals()])
    return form


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="new_formulation",
            description=(
                "Start a recipe. Add steps to it with add_step, then make it.\n\n"
                "Think of it as an assembly for liquids: an ordered list of operations "
                "on one vessel, producing one result."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "vessel": {
                        "type": "string",
                        "enum": ["beaker", "flask", "cylinder", "round"],
                        "description": "beaker, conical flask, graduated cylinder or round-bottom.",
                    },
                    "notes": {"type": "string", "description": "What it is for."},
                },
                "required": ["name"],
            },
        ),
        Tool(
            name="add_step",
            description=(
                "Append one operation.\n\n"
                "pour needs a chemical and an amount; stir, heat and wait need seconds. "
                "Order is preserved exactly as given, because in chemistry it decides "
                "the outcome - acid into water is not water into acid.\n\n"
                "The formulation is re-checked for incompatibilities after every step, "
                "so a problem surfaces as you build it rather than at the end."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "formulation": {"type": "string"},
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "chemical": {"type": "string"},
                    "amount": {"type": "number"},
                    "unit": {"type": "string"},
                    "seconds": {"type": "number"},
                    "note": {"type": "string", "description": "e.g. 'slowly, with cooling'."},
                },
                "required": ["formulation", "action"],
            },
        ),
        Tool(
            name="show_formulation",
            description=(
                "The full recipe: steps, what it consumes, whether you have the stock, "
                "and any safety warnings. Opens it on the lab bench."
            ),
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="list_formulations",
            description="Every recipe on the bench.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="make_formulation",
            description=(
                "Run a formulation for real: deducts every ingredient from the shelf.\n\n"
                "Refuses if stock is short, and refuses outright on a danger-level "
                "incompatibility rather than asking for confirmation."
            ),
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="test_formulation",
            description=(
                "Predict what a formulation produces before or after running it: the "
                "product, what it should look like, what to watch for, and whether it "
                "worked.\n\n"
                "Say plainly when there is no recognised reaction - most mixtures are "
                "just mixtures, and inventing a product name would be believed.\n\n"
                "For a dangerous combination this describes the consequence, which is "
                "why the lab refuses to run it. That is a warning, not a method."
            ),
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="formulate_from_mix",
            description=(
                "Turn a chemistry project into a runnable formulation.\n\n"
                "The project is a canvas - what a mix needs, side by side, in no "
                "particular order. This gives it an order: solvents go in first and "
                "the most reactive last, which is the safe direction, and a stir is "
                "inserted after each addition. Adjust the steps afterwards if the "
                "chemistry wants something different.\n\n"
                "The project is left untouched, so it can be sent again after edits."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "mix": {"type": "string", "description": "Project name or id. Defaults to the open one."},
                    "name": {"type": "string", "description": "Name for the formulation."},
                },
            },
        ),
        Tool(
            name="review_formulation",
            description=(
                "Look up what is actually in the open formulation and say what "
                "handling it demands.\n\n"
                "Pulls the published GHS classification and physical properties for "
                "each substance from PubChem, so this reports what is documented "
                "rather than what sounds right. Says plainly when a substance has no "
                "published classification, which is not the same as safe.\n\n"
                "Use before making or testing anything unfamiliar."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="delete_formulation",
            description="Remove a recipe from the bench.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
    ]


def _report(form: Formulation) -> str:
    lines = [f"{form.name} ({form.vessel})"]
    if form.notes:
        lines.append(form.notes)
    lines.append("")

    if form.steps:
        lines.extend(s.describe(i + 1) for i, s in enumerate(form.steps))
    else:
        lines.append("(no steps yet)")

    totals = form.totals()
    if totals:
        lines.append("")
        lines.append("Consumes:")
        ok, short = store().have(totals)
        for chemical, amount in totals:
            lines.append(f"  {chemical}: {amount:g}")
        if not ok:
            lines.append("")
            lines.append("Short on stock:")
            lines.extend(f"  {s}" for s in short)

    if form.warnings:
        lines.append("")
        lines.append("SAFETY:")
        lines.extend(f"  {w}" for w in form.warnings)
    return "\n".join(lines)


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "new_formulation":
        form = Formulation(
            name=safe_name(arguments["name"]),
            vessel=arguments.get("vessel", "beaker"),
            notes=arguments.get("notes", ""),
        )
        await asyncio.to_thread(form.save)
        await navigate("lab")
        return [TextContent(type="text", text=f"Started {form.name} on the bench.")]

    if name == "add_step":
        form = Formulation.load(arguments["formulation"])
        if not form:
            return [TextContent(type="text", text=f"No formulation called {arguments['formulation']}.")]

        action = arguments["action"]
        chemical = arguments.get("chemical", "")
        hazard = _hazard_of(chemical) if chemical else "unknown"
        step = Step(
            action=action,
            chemical=chemical,
            amount=float(arguments.get("amount", 0)),
            unit=arguments.get("unit", "ml"),
            seconds=float(arguments.get("seconds", 0)),
            note=arguments.get("note", ""),
            hazard=hazard,
            colour=colour_for(hazard),
        )
        form.steps.append(step)
        _rescan(form)
        await asyncio.to_thread(form.save)
        await navigate("lab")

        text = f"Added: {step.describe(len(form.steps))}"
        if form.warnings:
            text += "\n\nSAFETY:\n" + "\n".join(f"  {w}" for w in form.warnings)
        return [TextContent(type="text", text=text)]

    if name == "show_formulation":
        form = Formulation.load(arguments["name"])
        if not form:
            return [TextContent(type="text", text=f"No formulation called {arguments['name']}.")]
        _rescan(form)
        await asyncio.to_thread(form.save)
        await navigate("lab")
        return [TextContent(type="text", text=_report(form))]

    if name == "list_formulations":
        forms = await asyncio.to_thread(Formulation.all)
        if not forms:
            return [TextContent(type="text", text="Nothing on the bench yet.")]
        body = "\n".join(
            f"  {f.name}: {len(f.steps)} steps"
            + (f" - {len(f.warnings)} safety warning(s)" if f.warnings else "")
            for f in forms
        )
        return [TextContent(type="text", text=body)]

    if name == "make_formulation":
        form = Formulation.load(arguments["name"])
        if not form:
            return [TextContent(type="text", text=f"No formulation called {arguments['name']}.")]
        if not form.steps:
            return [TextContent(type="text", text=f"{form.name} has no steps.")]

        _rescan(form)
        blocking = [w for w in form.warnings if w.startswith("[DANGER]")]
        if blocking:
            return [
                TextContent(
                    type="text",
                    text=(
                        f"REFUSED: {form.name} contains a dangerous combination.\n\n"
                        + "\n".join(blocking)
                        + "\n\nChange the formulation. This is not a confirmation prompt."
                    ),
                )
            ]

        totals = form.totals()
        ok, short = await asyncio.to_thread(store().have, totals)
        if not ok:
            return [TextContent(type="text", text="Short on stock:\n" + "\n".join(f"  {s}" for s in short))]

        used: list[str] = []
        for chemical, amount in totals:
            done, message = await asyncio.to_thread(
                store().use, chemical, amount, f"formulation:{form.name}"
            )
            used.append(("  " if done else "  FAILED ") + message)

        await navigate("lab")
        tail = "\n\nSAFETY:\n" + "\n".join(f"  {w}" for w in form.warnings) if form.warnings else ""
        return [
            TextContent(
                type="text",
                text=f"Made {form.name}. Deducted from the shelf:\n" + "\n".join(used) + tail,
            )
        ]

    if name == "test_formulation":
        form = Formulation.load(arguments["name"])
        if not form:
            return [TextContent(type="text", text=f"No formulation called {arguments['name']}.")]
        _rescan(form)

        outcome = predict(
            [(s.chemical, s.amount, s.unit) for s in form.steps if s.action == "pour"],
            form.warnings,
        )
        lines = [
            f"{form.name}",
            "",
            f"Product:    {outcome.product}",
            f"Appearance: {outcome.appearance}",
            "",
            "What to watch for:",
        ]
        lines.extend(f"  - {o}" for o in outcome.observations)
        lines.append("")
        lines.append(("RESULT: " if outcome.succeeded else "OUTCOME: ") + outcome.verdict)
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "formulate_from_mix":
        from mcp_chemicals.projects import ChemProjectStore

        bench = ChemProjectStore(
            os.environ.get("JARVIS_CHEM_PROJECTS_DB", "data/chem-projects.db")
        )
        wanted = str(arguments.get("mix", "")).strip().lower()
        if wanted:
            rows = await asyncio.to_thread(bench.list)
            match = next(
                (r for r in rows if r["id"] == wanted or r["name"].lower() == wanted), None
            )
            if not match:
                return [TextContent(type="text", text=f"No project called {arguments['mix']}.")]
            project = await asyncio.to_thread(bench.get, match["id"])
        else:
            project = await asyncio.to_thread(bench.current)

        if not project or not project["liquids"]:
            return [TextContent(type="text", text="That project has nothing on its canvas.")]

        form = Formulation(
            name=unused_name(arguments.get("name") or project["name"]),
            vessel=project.get("vessel", "beaker"),
            notes=f"From the chemistry bench: {project['name']}",
        )

        # Solvent first, most reactive last. That is the safe direction to build
        # a mixture in, and it is the ordering a canvas cannot express.
        for entry in sorted(project["liquids"], key=lambda e: _ADD_ORDER.get(e.get("hazard", ""), 5)):
            hazard = entry.get("hazard") or _hazard_of(entry["name"])
            form.steps.append(
                Step(
                    action="pour",
                    chemical=entry["name"],
                    amount=float(entry.get("amount", 0)),
                    unit=entry.get("unit", "ml"),
                    hazard=hazard,
                    colour=colour_for(hazard),
                )
            )
            form.steps.append(Step(action="stir", seconds=20, note="until uniform"))

        _rescan(form)
        await asyncio.to_thread(form.save)
        await navigate("lab")

        text = f"Made {form.name} from {project['name']}: {len(form.steps)} steps."
        if form.warnings:
            text += "\n\nSAFETY:\n" + "\n".join(f"  {w}" for w in form.warnings)
        return [TextContent(type="text", text=text)]

    if name == "delete_formulation":
        form = Formulation.load(arguments["name"])
        if not form:
            return [TextContent(type="text", text=f"No formulation called {arguments['name']}.")]
        form.path.unlink(missing_ok=True)
        return [TextContent(type="text", text=f"Removed {form.name}.")]

    if name == "review_formulation":
        from .safety_review import render, review

        form = _store().current()
        if form is None:
            return [TextContent(type="text", text="No formulation open. Make or open one first.")]
        chemicals = form.chemicals()
        if not chemicals:
            return [TextContent(type="text", text="Nothing in this formulation yet.")]

        # Lookups hit the network on a cache miss, so they go to a thread
        # rather than stalling the server for the length of six web requests.
        result = await asyncio.to_thread(review, list(chemicals))
        text = render(result)

        # The class-based pairing check still has the last word: it is what
        # knows an acid must not meet a cyanide, which no single substance's
        # own classification says.
        if form.warnings:
            text += "\n\nCombination:\n" + "\n".join(f"  {w}" for w in form.warnings)
        if result.worst == "danger":
            text += (
                "\n\nSomething here is classified as a danger in its own right, "
                "before anything is mixed. Read the lines above before opening a bottle."
            )
        return [TextContent(type="text", text=text)]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
