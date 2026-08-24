"""mcp-search — the outside world.

Search finds pages; read_page reads one. Both are needed: a snippet tells you
a page exists, the page tells you the answer. Answering from snippets alone is
how you get confidently wrong.

Entirely key-free. No accounts, no quotas, no monthly ceiling on how much
Jarvis is allowed to look up - see providers.py for why that trade is made
and what it costs.
"""

from __future__ import annotations

import asyncio

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .fetch import UnsafeURL, get, readable_text
from .providers import engine_names, search

app = Server("mcp-search")


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="web_search",
            description=(
                "Search the web for current information.\n\n"
                "Use this for anything that changes: prices, news, releases, "
                "documentation, whether something still exists. Returns titles, URLs "
                "and snippets.\n\n"
                "Snippets are a map, not the territory. When the answer matters, "
                "follow up with read_page on the most promising result rather than "
                "answering from the snippet."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "count": {"type": "integer", "description": "Results to return, default 6."},
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="read_page",
            description=(
                "Fetch a web page and return its readable text, navigation stripped.\n\n"
                "Only public addresses are reachable - this cannot be used to reach "
                "localhost or the local network."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "max_chars": {"type": "integer", "description": "Default 6000."},
                },
                "required": ["url"],
            },
        ),
        Tool(
            name="search_status",
            description="Which search backend is active and how to upgrade it.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "web_search":
        query = arguments["query"]
        count = int(arguments.get("count", 6))
        try:
            results, problems = await search(query, count)
        except httpx.HTTPError as exc:
            return [TextContent(type="text", text=f"Search failed: {exc}")]

        if not results:
            detail = "; ".join(problems) or "no engine returned anything"
            return [TextContent(type="text", text=f"No results for {query!r} ({detail}).")]

        lines = [f"{len(results)} results for {query!r} (via {results[0].source}):\n"]
        for i, r in enumerate(results, 1):
            lines.append(f"{i}. {r.title}\n   {r.url}\n   {r.snippet}\n")
        if problems:
            # A degraded search should look degraded, not merely thin.
            lines.append(f"(fell back after: {'; '.join(problems)})")
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "read_page":
        url = arguments["url"]
        limit = int(arguments.get("max_chars", 6000))
        try:
            final_url, html = await get(url)
        except UnsafeURL as exc:
            return [TextContent(type="text", text=f"REFUSED: {exc}")]
        except httpx.HTTPError as exc:
            return [TextContent(type="text", text=f"Could not fetch {url}: {exc}")]

        text = await asyncio.to_thread(readable_text, html, limit)
        header = final_url if final_url == url else f"{url}\n(redirected to {final_url})"
        return [TextContent(type="text", text=f"{header}\n\n{text}")]

    if name == "search_status":
        return [
            TextContent(
                type="text",
                text=(
                    "Search engines, tried in order: "
                    + ", ".join(engine_names())
                    + ".\n\nNo API keys and no accounts, so there is no quota and no "
                    "monthly ceiling. The cost is that these are scraped endpoints: if "
                    "one starts refusing, the next in the chain takes over."
                ),
            )
        ]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
