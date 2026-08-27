"""mcp-assembly — parts in, finished prototype out.

mcp-cad makes one part at a time. This makes them into a machine: it works out
how the parts fit, positions every one of them, renders the assembled result,
and hands back the order to build it in.

The trick is that nothing here guesses at geometry. Parts declare their mating
features when they are designed (see `anchors.py`), so assembling is solving a
constraint graph rather than interpreting a mesh. That is what makes it both
automatic and trustworthy.

The OpenSCAD toolchain is imported from mcp-cad on purpose — one wrapper around
one external tool, per the repo's one-concept-one-place rule.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from jarvis_shared.console import navigate
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import ImageContent, TextContent, Tool
from mcp_cad.openscad import (
    estimate_filament_grams,
    estimate_volume_cm3,
    find_openscad,
    render_preview,
    render_stl,
)

from .anchors import Anchor, load_anchors, save_anchors
from .emit import assembly_scad, assembly_steps
from .solve import solve

app = Server("mcp-assembly")

DESIGNS = Path(os.environ.get("JARVIS_DESIGNS_DIR", "data/designs"))
ASSEMBLIES = Path(os.environ.get("JARVIS_ASSEMBLIES_DIR", "data/assemblies"))
DESIGNS.mkdir(parents=True, exist_ok=True)
ASSEMBLIES.mkdir(parents=True, exist_ok=True)

_ANCHOR_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "e.g. top_hole_left."},
        "kind": {
            "type": "string",
            "enum": ["hole", "pin", "slot", "tab", "face"],
            "description": "hole takes pin, slot takes tab, face seats on face.",
        },
        "pos": {
            "type": "array",
            "items": {"type": "number"},
            "minItems": 3,
            "maxItems": 3,
            "description": "[x,y,z] in the part's own coordinates, mm.",
        },
        "normal": {
            "type": "array",
            "items": {"type": "number"},
            "minItems": 3,
            "maxItems": 3,
            "description": "Direction the feature faces outward, e.g. [0,0,1].",
        },
        "size": {"type": "number", "description": "Diameter/width in mm. 0 for a face."},
    },
    "required": ["name", "kind", "pos", "normal"],
}


def _safe_name(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.strip())
    return (cleaned or "assembly")[:60]


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="set_anchors",
            description=(
                "Declare where a part can be joined to other parts.\n\n"
                "Do this in the same breath as building the part, while the intent is "
                "still known - the anchors are what make automatic assembly possible.\n\n"
                "Coordinates are the part's own, in mm, matching its OpenSCAD source. "
                "The normal points outward from the feature: a hole drilled down through "
                "the top face has normal [0,0,1]. A pin mates with a hole of the same "
                "diameter; a face seats on any other face."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "part": {"type": "string", "description": "Name of an existing built part."},
                    "anchors": {"type": "array", "items": _ANCHOR_SCHEMA},
                },
                "required": ["part", "anchors"],
            },
        ),
        Tool(
            name="auto_assemble",
            description=(
                "Fit parts together automatically and render the finished prototype.\n\n"
                "Give the parts; the solver pairs compatible anchors, positions every "
                "part, and returns a render plus the order to build it in. Parts that "
                "could not be attached are named explicitly rather than dropped.\n\n"
                "Look at the returned image before telling the user it is done."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Name for this assembly."},
                    "parts": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Names of built parts to assemble.",
                    },
                    "base": {
                        "type": "string",
                        "description": "Optional part to hold fixed. Defaults to the most connected.",
                    },
                },
                "required": ["name", "parts"],
            },
        ),
        Tool(
            name="exploded_view",
            description=(
                "Render an existing assembly with its parts pulled apart along their "
                "mate axes - the picture you want when showing how it goes together."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "distance": {
                        "type": "number",
                        "description": "Separation in mm per step. 15 is a good start.",
                    },
                },
                "required": ["name"],
            },
        ),
        Tool(
            name="check_fit",
            description=(
                "Check whether a set of parts will actually go together, before "
                "trying to assemble them.\n\n"
                "Reports which joints close, which nearly close and by how much, and "
                "which parts declared anchors that mate with nothing. Use this while "
                "designing a multi-part thing — auto_assemble tells you a part failed, "
                "this tells you its hole is 5.2mm and the pin is 6mm."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "parts": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["parts"],
            },
        ),
        Tool(
            name="assembly_status",
            description=(
                "What can be assembled right now: which parts have anchors declared, "
                "and whether the CAD toolchain is available."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


async def _render(scad_text: str, stem: str) -> tuple[str, Path | None, str]:
    """Compile a generated assembly document to STL and a preview PNG."""
    scad_path = ASSEMBLIES / f"{stem}.scad"
    stl_path = ASSEMBLIES / f"{stem}.stl"
    png_path = ASSEMBLIES / f"{stem}.png"
    scad_path.write_text(scad_text, encoding="utf-8")

    built = await asyncio.to_thread(render_stl, scad_path, stl_path)
    if not built.ok:
        return "", None, built.log

    preview = await asyncio.to_thread(render_preview, scad_path, png_path)
    return str(stl_path), (png_path if preview.ok and png_path.exists() else None), ""


def _image(png: Path) -> ImageContent:
    return ImageContent(
        type="image",
        data=base64.b64encode(png.read_bytes()).decode(),
        mimeType="image/png",
    )


async def _auto_assemble(name: str, parts: list[str], base: str | None) -> list:
    name = _safe_name(name)
    missing = [p for p in parts if not (DESIGNS / f"{p}.stl").exists()]
    if missing:
        return [
            TextContent(
                type="text",
                text=(
                    "These parts have not been built yet: "
                    + ", ".join(missing)
                    + ". Build them with build_part first."
                ),
            )
        ]

    anchors = {p: load_anchors(DESIGNS / f"{p}.json") for p in parts}
    without = [p for p, a in anchors.items() if not a]
    if without:
        return [
            TextContent(
                type="text",
                text=(
                    "No mating anchors declared on: "
                    + ", ".join(without)
                    + ".\nCall set_anchors for each part first - the solver needs to know "
                    "where they join. Nothing can be inferred from the mesh alone."
                ),
            )
        ]

    assembly = solve(anchors, base)
    scad = assembly_scad(assembly, DESIGNS)
    stl, png, error = await _render(scad, name)
    if error:
        return [TextContent(type="text", text=f"ASSEMBLY RENDER FAILED for {name}.\n\n{error}")]

    volume = await asyncio.to_thread(estimate_volume_cm3, Path(stl))
    grams = estimate_filament_grams(volume) if volume else None

    (ASSEMBLIES / f"{name}.json").write_text(
        json.dumps(
            {
                "name": name,
                "parts": parts,
                "base": assembly.placements[0].part if assembly.placements else None,
                # The full transform is persisted, not just the relationship,
                # so the 3D viewer can place parts without re-running the solve.
                "placements": [
                    {
                        "part": p.part,
                        "mated_to": p.mated_to,
                        "via": p.via,
                        "rot": [list(row) for row in p.rot],
                        "pos": list(p.pos),
                        "mate_axis": list(p.mate_axis),
                    }
                    for p in assembly.placements
                ],
                "unplaced": assembly.unplaced,
                "steps": assembly_steps(assembly),
                "volume_cm3": round(volume, 2) if volume else None,
                "grams": grams,
                "stl": stl,
                "built_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    placed = len(assembly.placements)
    summary = [f"Assembled {name}: {placed} of {len(parts)} parts placed."]
    if volume:
        summary.append(f"About {volume:.1f} cm3, roughly {grams} g of PLA at 20% infill.")
    if assembly.unplaced:
        summary.append("NOT placed: " + ", ".join(assembly.unplaced))
    summary.append("")
    summary.extend(assembly_steps(assembly))
    summary.append("")
    summary.append(f"STL at {stl}")

    # Show it rather than describe it. A finished build the user has to go and
    # find is the difference between a demo and a tool, and this removes any
    # chance of claiming something is on screen that isn't.
    if await navigate("assembly"):
        summary.append("(opened in the 3D viewer)")

    out: list = [TextContent(type="text", text="\n".join(summary))]
    if png:
        out.append(_image(png))
    return out


async def _exploded(name: str, distance: float) -> list:
    name = _safe_name(name)
    meta_path = ASSEMBLIES / f"{name}.json"
    if not meta_path.exists():
        return [
            TextContent(type="text", text=f"No assembly called {name}. Run auto_assemble first.")
        ]

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    parts = meta.get("parts", [])
    anchors = {p: load_anchors(DESIGNS / f"{p}.json") for p in parts}
    assembly = solve(anchors, meta.get("base"))

    scad = assembly_scad(assembly, DESIGNS, explode=distance)
    _, png, error = await _render(scad, f"{name}-exploded")
    if error:
        return [TextContent(type="text", text=f"EXPLODED RENDER FAILED.\n\n{error}")]

    out: list = [
        TextContent(
            type="text",
            text=f"Exploded view of {name}, {distance:.0f}mm separation per step.",
        )
    ]
    if png:
        out.append(_image(png))
    return out


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list:
    if name == "set_anchors":
        part = arguments["part"]
        meta_path = DESIGNS / f"{part}.json"
        if not (DESIGNS / f"{part}.stl").exists():
            return [TextContent(type="text", text=f"No built part called {part}.")]
        try:
            anchors = [
                Anchor(
                    name=a["name"],
                    kind=a["kind"],
                    pos=tuple(a["pos"]),
                    normal=tuple(a["normal"]),
                    size=float(a.get("size", 0.0)),
                )
                for a in arguments["anchors"]
            ]
        except (KeyError, TypeError, ValueError) as exc:
            return [TextContent(type="text", text=f"Bad anchor definition: {exc}")]

        save_anchors(meta_path, anchors)
        listing = "\n".join(
            f"  {a.name}: {a.kind}"
            + (f" {a.size:g}mm" if a.size else "")
            + f" at {tuple(round(v, 1) for v in a.pos)} facing {tuple(round(v, 2) for v in a.normal)}"
            for a in anchors
        )
        return [
            TextContent(type="text", text=f"{part} now has {len(anchors)} anchors:\n{listing}")
        ]

    if name == "auto_assemble":
        return await _auto_assemble(
            arguments["name"], list(arguments["parts"]), arguments.get("base")
        )

    if name == "exploded_view":
        return await _exploded(arguments["name"], float(arguments.get("distance", 15.0)))

    if name == "check_fit":
        from .fit import check, render

        parts = [str(p) for p in arguments.get("parts", []) if str(p).strip()]
        if len(parts) < 2:
            return [TextContent(
                type="text",
                text="Give at least two parts — fit is a question about a pair.",
            )]
        return [TextContent(type="text", text=render(check(parts)))]

    if name == "assembly_status":
        rows = []
        for meta in sorted(DESIGNS.glob("*.json")):
            part = meta.stem
            count = len(load_anchors(meta))
            rows.append(
                f"  {part}: {count} anchors"
                if count
                else f"  {part}: none - not assemblable yet"
            )
        exe = find_openscad()
        text = (
            (f"OpenSCAD: {exe}" if exe else "OpenSCAD NOT installed - assembly cannot render.")
            + "\n\nParts:\n"
            + ("\n".join(rows) if rows else "  (no parts built yet)")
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
