"""Anthropic Claude provider — streaming, tool use, prompt caching."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

from anthropic import AsyncAnthropic
from jarvis_shared import (
    Message,
    ProviderCaps,
    Role,
    Stop,
    StreamEvent,
    SystemBlock,
    TextDelta,
    ToolSpec,
    ToolUseEnd,
    ToolUseInput,
    ToolUseStart,
    Usage,
)

from .base import CacheHints, LLMProvider, StreamContext


# Rough per-1M pricing (USD). Update when Anthropic changes prices.
# Cache-read is ~10% of input; cache-write is ~125% of input.
_PRICING = {
    "claude-opus-4-7": {"in": 15.00, "out": 75.00, "cache_read": 1.50, "cache_write": 18.75},
    "claude-sonnet-4-6": {"in": 3.00, "out": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "claude-sonnet-4-7": {"in": 3.00, "out": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "claude-haiku-4-5-20251001": {"in": 1.00, "out": 5.00, "cache_read": 0.10, "cache_write": 1.25},
}


def _msg_to_anthropic(m: Message) -> dict[str, Any]:
    if m.role == Role.tool:
        # Tool results ride on the user role in Anthropic's message shape
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": tr.tool_use_id,
                    "content": tr.content if isinstance(tr.content, list) else [{"type": "text", "text": tr.content}],
                    "is_error": tr.is_error,
                }
                for tr in m.tool_results
            ],
        }
    if m.tool_calls:
        blocks: list[dict[str, Any]] = []
        if isinstance(m.content, str) and m.content:
            blocks.append({"type": "text", "text": m.content})
        elif isinstance(m.content, list):
            blocks.extend(m.content)
        for tc in m.tool_calls:
            blocks.append({"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.input})
        return {"role": m.role.value, "content": blocks}
    return {"role": m.role.value, "content": m.content}


def _system_blocks(system: list[SystemBlock], cache: CacheHints | None) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for i, sb in enumerate(system):
        block: dict[str, Any] = {"type": "text", "text": sb.text}
        if sb.cache or (cache and cache.cache_system and i == len(system) - 1):
            block["cache_control"] = {"type": "ephemeral"}
        blocks.append(block)
    return blocks


def _tools_payload(tools: list[ToolSpec] | None, cache: CacheHints | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    payload: list[dict[str, Any]] = []
    for i, t in enumerate(tools):
        entry: dict[str, Any] = {
            "name": t.name,
            "description": t.description,
            "input_schema": t.input_schema,
        }
        # Cache the whole tool list by marking the last tool
        if cache and cache.cache_tools and i == len(tools) - 1:
            entry["cache_control"] = {"type": "ephemeral"}
        payload.append(entry)
    return payload


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str, default_model: str, max_tokens: int = 4096) -> None:
        self._client = AsyncAnthropic(api_key=api_key)
        self._default_model = default_model
        self._default_max_tokens = max_tokens

    @property
    def capabilities(self) -> ProviderCaps:
        return ProviderCaps(vision=True, tool_use="strong", caching=True, max_ctx=200_000, streaming=True)

    def count_tokens(self, ctx: StreamContext) -> int:
        # Rough estimate: chars/3.5. Anthropic offers a count endpoint but this is fine for gating.
        approx = sum(len(m.content) if isinstance(m.content, str) else len(json.dumps(m.content)) for m in ctx.messages)
        approx += sum(len(sb.text) for sb in ctx.system)
        return int(approx / 3.5)

    def estimate_cost_usd(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
        p = _PRICING.get(self._default_model) or _PRICING["claude-sonnet-4-6"]
        return (
            (input_tokens - cached_tokens) * p["in"] / 1_000_000
            + cached_tokens * p["cache_read"] / 1_000_000
            + output_tokens * p["out"] / 1_000_000
        )

    async def stream(self, ctx: StreamContext) -> AsyncIterator[StreamEvent]:
        model = ctx.model_override or self._default_model
        max_tokens = ctx.max_tokens or self._default_max_tokens
        anthropic_messages = [_msg_to_anthropic(m) for m in ctx.messages if m.role != Role.system]
        system = _system_blocks(ctx.system, ctx.cache)
        tools = _tools_payload(ctx.tools, ctx.cache)

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": anthropic_messages,
            "system": system,
            "max_tokens": max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
        if ctx.stop:
            kwargs["stop_sequences"] = ctx.stop

        tool_input_buffers: dict[int, str] = {}
        tool_ids: dict[int, str] = {}
        tool_names: dict[int, str] = {}
        current_stop_reason: str = "end_turn"
        input_tokens = 0
        output_tokens = 0
        cache_read = 0
        cache_creation = 0

        async with self._client.messages.stream(**kwargs) as stream:
            async for event in stream:
                etype = getattr(event, "type", "")
                if etype == "content_block_start":
                    block = event.content_block
                    if block.type == "tool_use":
                        tool_ids[event.index] = block.id
                        tool_names[event.index] = block.name
                        tool_input_buffers[event.index] = ""
                        yield ToolUseStart(id=block.id, name=block.name)
                elif etype == "content_block_delta":
                    delta = event.delta
                    dtype = getattr(delta, "type", "")
                    if dtype == "text_delta":
                        yield TextDelta(text=delta.text)
                    elif dtype == "input_json_delta":
                        buf = tool_input_buffers.get(event.index, "")
                        tool_input_buffers[event.index] = buf + delta.partial_json
                        yield ToolUseInput(id=tool_ids[event.index], partial_json=delta.partial_json)
                elif etype == "content_block_stop":
                    if event.index in tool_ids:
                        raw = tool_input_buffers.get(event.index, "") or "{}"
                        try:
                            parsed = json.loads(raw)
                        except json.JSONDecodeError:
                            parsed = {}
                        yield ToolUseEnd(id=tool_ids[event.index], input=parsed)
                elif etype == "message_delta":
                    usage = getattr(event, "usage", None)
                    if usage:
                        output_tokens += getattr(usage, "output_tokens", 0) or 0
                    if event.delta and getattr(event.delta, "stop_reason", None):
                        current_stop_reason = event.delta.stop_reason
                elif etype == "message_start":
                    m = event.message
                    u = m.usage
                    input_tokens = getattr(u, "input_tokens", 0) or 0
                    cache_read = getattr(u, "cache_read_input_tokens", 0) or 0
                    cache_creation = getattr(u, "cache_creation_input_tokens", 0) or 0
                    output_tokens += getattr(u, "output_tokens", 0) or 0

        yield Usage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read,
            cache_creation_tokens=cache_creation,
        )
        yield Stop(reason=current_stop_reason)
