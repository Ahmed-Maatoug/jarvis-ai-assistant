"""mcp-ui — Jarvis can drive his own interface.

Without this he can describe the console but not touch it, which produces a
specific failure: asked to show something, he says it is on screen. He has no
way to know that and no way to make it so. These tools close that gap - after
calling show_view, the claim is true because he made it true.
"""

from __future__ import annotations

import asyncio

from jarvis_shared.console import navigate
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

app = Server("mcp-ui")

VIEWS = {
    "console": "the conversation and activity log",
    "workshop": "the drag-and-drop build surface and materials",
    "assembly": "the 3D assembly viewer, with build playback",
    "skills": "the tool and skill listing",
}


@app.list_tools()
async def list_tools() -> list[Tool]:
    listing = "\n".join(f"  {name} - {what}" for name, what in VIEWS.items())
    return [
        Tool(
            name="show_view",
            description=(
                "Switch the console the user is looking at to a different view.\n\n"
                f"Views:\n{listing}\n\n"
                "Use this whenever you want the user to see something rather than read "
                "about it - after building an assembly, when discussing stock, when "
                "showing what tools exist.\n\n"
                "Never claim something is on screen without calling this first. You "
                "cannot see the interface; this is the only way to know what it shows."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "view": {"type": "string", "enum": sorted(VIEWS)},
                },
                "required": ["view"],
            },
        ),
        Tool(
            name="ui_state",
            description="Which views exist and whether a console is actually connected.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "show_view":
        view = str(arguments.get("view", "")).strip().lower()
        if view not in VIEWS:
            return [
                TextContent(
                    type="text",
                    text=f"Unknown view {view!r}. Choose one of: {', '.join(sorted(VIEWS))}.",
                )
            ]
        if await navigate(view):
            return [TextContent(type="text", text=f"Console switched to the {view} view.")]
        return [
            TextContent(
                type="text",
                text=(
                    f"Could not switch to {view} - no console is connected, or core is "
                    "not reachable. Do not tell the user it is on screen."
                ),
            )
        ]

    if name == "ui_state":
        import httpx

        for base in ("http://127.0.0.1:8765", "https://127.0.0.1:8766"):
            try:
                async with httpx.AsyncClient(timeout=4.0, verify=False) as client:
                    r = await client.get(f"{base}/api/ui/state")
                if r.status_code == 200:
                    d = r.json()
                    return [
                        TextContent(
                            type="text",
                            text=(
                                f"Views: {', '.join(d.get('views', []))}.\n"
                                f"Consoles connected: {d.get('connected_clients', 0)}."
                            ),
                        )
                    ]
            except httpx.HTTPError:
                continue
        return [TextContent(type="text", text="Core is not reachable; no console to drive.")]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
