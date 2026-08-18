"""Model routing: picks the provider + model for each request.

Providers are held in a name->provider map so new backends (claude_cli,
anthropic, ollama, ...) can be added without changing this signature.

Policy:
  general  -> the configured default provider
  coder    -> a stronger model on the same provider, when it defines one
  cheap    -> a smaller model for classification/intent
  offline  -> fall back to a local provider if one is configured
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .base import LLMProvider

TaskKind = Literal["general", "coder", "cheap", "classify"]


@dataclass(slots=True)
class RoutedModel:
    provider: LLMProvider
    model: str


@dataclass
class LLMRouter:
    providers: dict[str, LLMProvider]
    default_provider: str
    models: dict[str, dict[str, str]] = field(default_factory=dict)
    offline_provider: str | None = None

    def route(self, kind: TaskKind = "general", *, offline: bool = False) -> RoutedModel:
        name = self.default_provider
        if offline and self.offline_provider and self.offline_provider in self.providers:
            name = self.offline_provider

        provider = self.providers.get(name)
        if provider is None:
            if not self.providers:
                raise RuntimeError("No LLM providers configured. Set one up in config/jarvis.yaml.")
            name, provider = next(iter(self.providers.items()))

        per_provider = self.models.get(name, {})
        model = per_provider.get(kind) or per_provider.get("general") or ""
        return RoutedModel(provider, model)

    @property
    def active_name(self) -> str:
        return self.default_provider if self.default_provider in self.providers else next(iter(self.providers), "")


_router: LLMRouter | None = None


def get_router() -> LLMRouter:
    if _router is None:
        raise RuntimeError("LLM router not initialized. Call init_router() first.")
    return _router


def init_router(router: LLMRouter) -> None:
    global _router
    _router = router
