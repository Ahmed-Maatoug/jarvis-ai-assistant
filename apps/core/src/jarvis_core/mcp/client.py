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

    async def call(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        assert self._session is not None
        result = await self._session.call_tool(name, args or {})
        parts: list[str] = []
        for c in result.content:
            if hasattr(c, "text"):
                parts.append(c.text)
            else:
                parts.append(str(c))
        return "\n".join(parts), bool(result.isError)

    async def stop(self) -> None:
        await self._stack.aclose()
        self._session = None
