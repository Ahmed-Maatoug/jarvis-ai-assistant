"""mcp-cad — describe a part, get something printable.

The loop this enables: say what you need, Jarvis writes the OpenSCAD, compiles
it to STL, looks at a render of its own output, and tells you what it weighs.
When something is wrong you say so in words and it edits the script, because the
design is code rather than a mesh.

Jarvis writes the OpenSCAD itself — that is the half a language model is good at.
This server only compiles, renders and measures.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import ImageContent, TextContent, Tool

from .openscad import (
    estimate_filament_grams,
    estimate_volume_cm3,
    find_openscad,
    render_preview,
    render_stl,
)

app = Server("mcp-cad")
DESIGNS = Path(os.environ.get("JARVIS_DESIGNS_DIR", "data/designs"))
DESIGNS.mkdir(parents=True, exist_ok=True)


def _safe_name(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.strip())
    return (cleaned or "part")[:60]


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="build_part",
            description=(
                "Compile OpenSCAD source into a printable STL and return a render of it.\n\n"
                "You write the OpenSCAD yourself. Write it parametrically — put dimensions "
                "in named variables at the top — so it can be adjusted later without a "
                "rewrite. Use $fn=64 for smooth curves.\n\n"
                "Declare anchors in the same call. A part built without them cannot be "
                "assembled to anything, and coming back to add them later means "
                "reconstructing where the features were — which is the step that gets "
                "skipped and leaves a shape nothing attaches to.\n\n"
                "If compilation fails you get the exact error back; fix the script and "
                "call again. Look at the returned image to check the result matches what "
                "was asked for before telling the user it is done."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Short name, e.g. 'motor-bracket'."},
                    "scad": {"type": "string", "description": "Complete OpenSCAD source."},
                    "notes": {"type": "string", "description": "What it is and key dimensions."},
                    "anchors": {
                        "type": "array",
                        "description": (
                            "Where this part joins others, declared now rather than "
                            "later. A part built without them is a shape nothing can "
                            "be attached to. hole takes pin, slot takes tab, face "
                            "seats on face; coordinates are the part's own, in mm, "
                            "and the normal points outward from the feature."
                        ),
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "kind": {
                                    "type": "string",
                                    "enum": ["hole", "pin", "slot", "tab", "face"],
                                },
                                "pos": {
                                    "type": "array", "items": {"type": "number"},
                                    "minItems": 3, "maxItems": 3,
                                },
                                "normal": {
                                    "type": "array", "items": {"type": "number"},
                                    "minItems": 3, "maxItems": 3,
                                },
                                "size": {"type": "number", "description": "Diameter or width, mm."},
                            },
                            "required": ["name", "kind", "pos", "normal", "size"],
                        },
                    },
                },
                "required": ["name", "scad"],
            },
        ),
        Tool(
            name="build_hardware",
            description=(
                "Build a piece of standard hardware from its designation, with the "
                "anchors that let the assembler use it.\n\n"
                "Socket cap screws, hex nuts, washers, deep-groove bearings, smooth "
                "rod and aluminium extrusion. Nobody should have to model an M3 bolt "
                "before it can go in an assembly.\n\n"
                "Give the name as it is written: 'M3x12 socket cap screw', "
                "'608 bearing', 'smooth rod 8mm'. Anything that is not standard "
                "hardware is refused rather than invented — those want build_part."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "designation": {"type": "string"},
                },
                "required": ["designation"],
            },
        ),
        Tool(
            name="tweak_part",
            description=(
                "Change one dimension of an existing part and rebuild it.\n\n"
                "Parts are written with their dimensions as named variables at the "
                "top, so this edits that one assignment and recompiles. Use it "
                "instead of rewriting the whole script to move a number: rewriting "
                "risks changing something else by accident, and loses whatever was "
                "already correct."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The part to change."},
                    "variable": {"type": "string", "description": "e.g. 'band_od'."},
                    "value": {"type": "number", "description": "Its new value, in mm."},
                },
                "required": ["name", "variable", "value"],
            },
        ),
        Tool(
            name="print_advice",
            description=(
                "Which way up to print a part, and whether it needs supports or a "
                "brim.\n\n"
                "A part can be geometrically perfect and still fail on the bed. "
                "Orientation is the choice that decides it and a slicer will not "
                "make it for you — the same part on its side may need scaffolding "
                "through the middle and on its end need none."
            ),
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="fit_advice",
            description=(
                "What gap to leave between two parts that meet, or what fit two "
                "real dimensions already produce.\n\n"
                "Give hole and pin to check what you have drawn, or give one and an "
                "intent to be told the other. Printed clearances are much larger "
                "than machined ones, so a fit that looks right on paper binds solid "
                "in PLA. Call this before choosing a diameter rather than after the "
                "print fails."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "hole_mm": {"type": "number"},
                    "pin_mm": {"type": "number"},
                    "intent": {
                        "type": "string",
                        "description": "press, snug, close running, free running or loose.",
                    },
                },
            },
        ),
        Tool(
            name="list_designs",
            description="List parts that have been built, with their size and weight.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="get_design_source",
            description="Read back the OpenSCAD source of a part, to modify it.",
            inputSchema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        ),
        Tool(
            name="cad_status",
            description="Check whether the CAD toolchain is available.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


def _meta_path(name: str) -> Path:
    return DESIGNS / f"{name}.json"


async def _build(name: str, scad: str, notes: str) -> list[TextContent | ImageContent]:
    name = _safe_name(name)
    scad_path = DESIGNS / f"{name}.scad"
    stl_path = DESIGNS / f"{name}.stl"
    png_path = DESIGNS / f"{name}.png"
    scad_path.write_text(scad, encoding="utf-8")

    result = await asyncio.to_thread(render_stl, scad_path, stl_path)
    if not result.ok:
        return [
            TextContent(
                type="text",
                text=f"BUILD FAILED for {name}. Fix the script and try again.\n\n{result.log}",
            )
        ]

    volume = await asyncio.to_thread(estimate_volume_cm3, stl_path)
    grams = estimate_filament_grams(volume) if volume else None

    _meta_path(name).write_text(
        json.dumps(
            {
                "name": name,
                "notes": notes,
                "volume_cm3": round(volume, 2) if volume else None,
                "grams": grams,
                "stl": str(stl_path),
                "built_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    summary = f"Built {name}. STL at {stl_path}."
    if volume:
        summary += f" Roughly {volume:.1f} cm3 of geometry, about {grams} g of PLA at 20% infill."

    out: list[TextContent | ImageContent] = [TextContent(type="text", text=summary)]

    preview = await asyncio.to_thread(render_preview, scad_path, png_path)
    if preview.ok and png_path.exists():
        # Returned as an image so the model can actually inspect its own output
        # rather than trusting that the script did what it intended.
        out.append(
            ImageContent(
                type="image",
                data=base64.b64encode(png_path.read_bytes()).decode(),
                mimeType="image/png",
            )
        )
    return out


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent | ImageContent]:
    if name == "build_part":
        built = await _build(
            arguments["name"], arguments["scad"], arguments.get("notes", "")
        )
        # Anchors go on in the same act as the build. Split across two calls,
        # the second one is the one that gets forgotten.
        if anchors := arguments.get("anchors"):
            meta = _meta_path(_safe_name(arguments["name"]))
            if meta.is_file():
                data = json.loads(meta.read_text(encoding="utf-8"))
                data["anchors"] = anchors
                meta.write_text(json.dumps(data, indent=2), encoding="utf-8")
                built.append(TextContent(
                    type="text",
                    text=f"{len(anchors)} anchor(s) declared — this part can be assembled.",
                ))

        # Look at what actually came out. OpenSCAD does what the script says,
        # which is not the same as what it meant: a cut spanning the full width
        # instead of half deletes the whole shell and still compiles. The build
        # reports success either way, so the mesh has to be inspected.
        from .inspect import check

        stl = DESIGNS / f"{_safe_name(arguments['name'])}.stl"
        if stl.is_file():
            report = check(stl, anchors=arguments.get("anchors") or [],
                           scad=arguments.get("scad", ""))
            if report.problems or report.notes:
                headline = (
                    "This does not look right — check the render before going further:"
                    if report.problems
                    else "Worth a look:"
                )
                built.append(TextContent(
                    type="text", text=f"{headline}\n{report.text()}",
                ))
        return built

    if name == "tweak_part":
        import re as _re

        part = _safe_name(arguments["name"])
        scad_path = DESIGNS / f"{part}.scad"
        if not scad_path.is_file():
            return [TextContent(type="text", text=f"No part called {part!r} to change.")]

        source = scad_path.read_text(encoding="utf-8")
        variable = str(arguments["variable"]).strip()
        value = float(arguments["value"])
        # A declaration starts either at the beginning of a line or straight
        # after a semicolon -- parts are written "band_od = 64; band_id = 56;"
        # with several on one line. Anchoring to line start alone meant only
        # the first dimension on each line could ever be changed, and the rest
        # reported as not existing.
        pattern = _re.compile(
            rf"(?m)(^|;)(\s*{_re.escape(variable)}\s*=\s*)([\d.]+)(\s*;)"
        )
        if not pattern.search(source):
            # Lookbehind rather than a consuming prefix: findall does not
            # overlap, so matching the ";" would eat the delimiter the next
            # declaration on the same line needs, and list every other one.
            names = _re.findall(
                r"(?m)(?:(?<=^)|(?<=;))\s*([A-Za-z_]\w*)\s*=\s*[\d.]+\s*;", source
            )
            return [TextContent(type="text", text=(
                f"{part} has no dimension called {variable!r}. It has: "
                + ", ".join(sorted(set(names)))
            ))]

        was = pattern.search(source).group(3)
        updated = pattern.sub(
            lambda m: f"{m.group(1)}{m.group(2)}{value:g}{m.group(4)}",
            source, count=1,
        )

        meta = _meta_path(part)
        notes = ""
        if meta.is_file():
            try:
                notes = json.loads(meta.read_text(encoding="utf-8")).get("notes", "")
            except (json.JSONDecodeError, OSError):
                pass

        out = await _build(part, updated, notes)
        out.insert(0, TextContent(
            type="text", text=f"{variable}: {was} -> {value:g}mm.",
        ))
        # Anchors live in the metadata and survive a rebuild, but a dimension
        # change can move the feature an anchor refers to, so it is checked
        # again rather than assumed still right.
        from .inspect import check

        stl = DESIGNS / f"{part}.stl"
        if stl.is_file() and meta.is_file():
            try:
                anchors = json.loads(meta.read_text(encoding="utf-8")).get("anchors", [])
            except (json.JSONDecodeError, OSError):
                anchors = []
            report = check(stl, anchors=anchors, scad=updated)
            if report.problems or report.notes:
                out.append(TextContent(type="text", text=report.text()))
        return out

    if name == "print_advice":
        from .printing import advise

        part = _safe_name(arguments["name"])
        stl = DESIGNS / f"{part}.stl"
        if not stl.is_file():
            return [TextContent(type="text", text=f"No part called {part!r}.")]
        text = advise(stl).text() or "Nothing to say about how to print it."
        return [TextContent(type="text", text=text)]

    if name == "fit_advice":
        from .fits import advise as fit_advise, hole_for, pin_for, table

        hole = arguments.get("hole_mm")
        pin = arguments.get("pin_mm")
        intent = str(arguments.get("intent") or "").strip()

        if hole is not None and pin is not None:
            return [TextContent(type="text", text=fit_advise(float(hole), float(pin), intent))]
        if pin is not None and intent:
            return [TextContent(type="text", text=(
                f"For a {intent} fit on a {float(pin):g}mm pin, make the hole "
                f"{hole_for(float(pin), intent):.2f}mm."
            ))]
        if hole is not None and intent:
            return [TextContent(type="text", text=(
                f"For a {intent} fit in a {float(hole):g}mm hole, make the pin "
                f"{pin_for(float(hole), intent):.2f}mm."
            ))]
        return [TextContent(type="text", text=table())]

    if name == "build_hardware":
        from .hardware import catalogue, make

        part = make(str(arguments["designation"]))
        if part is None:
            return [TextContent(
                type="text",
                text=(
                    f"{arguments['designation']!r} is not standard hardware I can "
                    "generate, so it wants designing rather than looking up — use "
                    "build_part.\n\nWhat I can generate:\n  "
                    + "\n  ".join(catalogue())
                ),
            )]

        built = await _build(part.name, part.scad, part.notes)
        # Anchors are the whole point: without them the solver can see the part
        # and still not know where it joins.
        meta = _meta_path(_safe_name(part.name))
        if meta.is_file():
            data = json.loads(meta.read_text(encoding="utf-8"))
            data["anchors"] = [a.as_dict() for a in part.anchors]
            meta.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return built

    if name == "list_designs":
        items = []
        for meta in sorted(DESIGNS.glob("*.json")):
            try:
                items.append(json.loads(meta.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001
                continue
        text = json.dumps(items, indent=2) if items else "(nothing built yet)"
        return [TextContent(type="text", text=text)]

    if name == "get_design_source":
        path = DESIGNS / f"{_safe_name(arguments['name'])}.scad"
        text = path.read_text(encoding="utf-8") if path.exists() else "no such design"
        return [TextContent(type="text", text=text)]

    if name == "cad_status":
        exe = find_openscad()
        text = (
            f"OpenSCAD found at {exe}. Ready to build."
            if exe
            else "OpenSCAD is not installed. Install with: winget install OpenSCAD.OpenSCAD"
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
