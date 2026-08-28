"""Thin async MCP client over stdio subprocess.

Wraps the official `mcp` Python SDK. Each server is one subprocess we talk to
via stdio. `list_tools()` + `call_tool()` are what the orchestrator needs.
"""

from __future__ import annotations

import asyncio
import os
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ..settings import MCPServerConfig


@dataclass
class MCPToolRef:
    server: str
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass
class MCPClient:
    config: MCPServerConfig
    _stack: AsyncExitStack = field(default_factory=AsyncExitStack)
    _session: ClientSession | None = None
    _tools: list[MCPToolRef] = field(default_factory=list)

    async def start(self) -> None:
        # Inherit the full environment. A hand-picked subset looks safer but
        # these servers are our own code, and starving them breaks tools in
        # ways that are hard to attribute: git hung for two minutes inside a
        # server missing HOME and the rest of its usual environment.
        env = {**os.environ, **(self.config.env or {})}
        params = StdioServerParameters(
            command=self.config.command, args=self.config.args, env=env or None
        )
        transport = await self._stack.enter_async_context(stdio_client(params))
        read, write = transport
        session = await self._stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        self._session = session
        await self._refresh_tools()

    async def _refresh_tools(self) -> None:
        assert self._session is not None
        result = await self._session.list_tools()
        self._tools = [
            MCPToolRef(
                server=self.config.name,
                name=t.name,
                description=t.description or "",
                input_schema=t.inputSchema or {"type": "object", "properties": {}},
            )
            for t in result.tools
        ]

    @property
    def tools(self) -> list[MCPToolRef]:
        return list(self._tools)

    async def call(self, name: str, args: dict[str, Any]) -> tuple[str | list[dict[str, Any]], bool]:
        """Run a tool and return its result in a form the model can use.

        Text comes back as a string, which is what nearly every tool returns
        and what the rest of the pipeline expects.

        An image has to come back as a block. Falling through to `str(c)` turns
        a screenshot into a Python repr of its own base64 — roughly a quarter
        of a million tokens of characters that the model reads as text and
        cannot see. mcp-pc-control was already careful to return a real image
        block; this is where that care was being undone.
        """
        assert self._session is not None
        result = await self._session.call_tool(name, args or {})

        blocks: list[dict[str, Any]] = []
        has_image = False
        for c in result.content:
            data = getattr(c, "data", None)
            mime = getattr(c, "mimeType", None)
            if getattr(c, "type", "") == "image" and data and mime:
                has_image = True
                blocks.append({
                    "type": "image",
                    "source": {"type": "base64", "media_type": mime, "data": data},
                })
            elif hasattr(c, "text"):
                blocks.append({"type": "text", "text": c.text})
            else:
                blocks.append({"type": "text", "text": str(c)})

        if not has_image:
            # The overwhelmingly common case, kept as a plain string so nothing
            # downstream has to care that blocks exist.
            return "\n".join(b["text"] for b in blocks), bool(result.isError)
        return blocks, bool(result.isError)

    async def stop(self) -> None:
        await self._stack.aclose()
        self._session = None
