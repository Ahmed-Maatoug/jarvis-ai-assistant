"""Provider-agnostic LLM interface.

Every provider (Anthropic, Ollama, ...) implements the same Protocol so the
orchestrator never needs to know which brain is running. Streaming events are
normalized to `StreamEvent` from jarvis_shared.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import AsyncIterator, Protocol, runtime_checkable

from jarvis_shared import Message, ProviderCaps, StreamEvent, SystemBlock, ToolSpec


@dataclass(slots=True)
class CacheHints:
    """Which prefix blocks should be marked as cacheable."""

    cache_system: bool = True
    cache_tools: bool = True
    cache_first_n_messages: int = 0


@dataclass(slots=True)
class StreamContext:
    messages: list[Message]
    system: list[SystemBlock]
    tools: list[ToolSpec] | None = None
    max_tokens: int = 4096
    stop: list[str] | None = None
    cache: CacheHints | None = None
    model_override: str | None = None


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    async def stream(self, ctx: StreamContext) -> AsyncIterator[StreamEvent]:
        ...

    def count_tokens(self, ctx: StreamContext) -> int:
        ...

    @property
    def capabilities(self) -> ProviderCaps:
        ...

    def estimate_cost_usd(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
        ...
