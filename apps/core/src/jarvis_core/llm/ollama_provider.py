"""Ollama provider stub — Phase 7. Same Protocol as Anthropic.

Kept intentionally minimal so we prove the abstraction holds. Wire up
`ollama` HTTP client + function-calling adapter in Phase 7.
"""

from __future__ import annotations

from typing import AsyncIterator

from jarvis_shared import ProviderCaps, Stop, StreamEvent, TextDelta, Usage

from .base import LLMProvider, StreamContext


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, base_url: str, default_model: str) -> None:
        self._base_url = base_url
        self._default_model = default_model

    @property
    def capabilities(self) -> ProviderCaps:
        return ProviderCaps(vision=False, tool_use="weak", caching=False, max_ctx=32_000, streaming=True)

    def count_tokens(self, ctx: StreamContext) -> int:
        approx = sum(len(m.content) if isinstance(m.content, str) else 0 for m in ctx.messages)
        return int(approx / 3.5)

    def estimate_cost_usd(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
        return 0.0

    async def stream(self, ctx: StreamContext) -> AsyncIterator[StreamEvent]:
        yield TextDelta(text="[ollama provider not implemented yet — Phase 7]")
        yield Usage()
        yield Stop(reason="end_turn")
