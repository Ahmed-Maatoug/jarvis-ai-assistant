"""Build the LLM router from config. Single place providers get constructed."""

from __future__ import annotations

from pathlib import Path

from .. import logging as jlog
from ..settings import Env, JarvisConfig
from .base import LLMProvider
from .router import LLMRouter

log = jlog.get(__name__)


def build_router(
    env: Env,
    cfg: JarvisConfig,
    *,
    mcp_config_path: str | Path | None = None,
    memory_db: str | Path | None = None,
) -> LLMRouter:
    providers: dict[str, LLMProvider] = {}
    models: dict[str, dict[str, str]] = {}

    for name, pc in cfg.llm.providers.items():
        if not pc.enabled:
            continue
        try:
            if name == "claude_cli":
                from .claude_cli_provider import ClaudeCLIProvider

                providers[name] = ClaudeCLIProvider(
                    model=pc.model or "sonnet",
                    cli_path=pc.cli_path or None,
                    mcp_config_path=mcp_config_path,
                    mcp_server_names=[s.name for s in cfg.mcp.servers],
                    permission_mode=pc.permission_mode,
                    keep_builtin_tools=pc.keep_builtin_tools,
                    timeout_seconds=pc.timeout_seconds,
                    memory_db=memory_db,
                )
            elif name == "anthropic":
                if not env.ANTHROPIC_API_KEY:
                    log.info("llm.provider_skipped", provider=name, why="no ANTHROPIC_API_KEY")
                    continue
                from .anthropic_provider import AnthropicProvider

                providers[name] = AnthropicProvider(
                    api_key=env.ANTHROPIC_API_KEY,
                    default_model=pc.model,
                    max_tokens=pc.max_tokens,
                )
            elif name == "ollama":
                from .ollama_provider import OllamaProvider

                providers[name] = OllamaProvider(base_url=pc.base_url, default_model=pc.model)
            else:
                log.warning("llm.provider_unknown", provider=name)
                continue
        except Exception as exc:  # noqa: BLE001
            log.warning("llm.provider_init_failed", provider=name, error=str(exc))
            continue

        models[name] = {
            "general": pc.model,
            "coder": pc.coder_model or pc.model,
            "cheap": pc.cheap_model or pc.model,
            "classify": pc.cheap_model or pc.model,
        }
        log.info("llm.provider_ready", provider=name, model=pc.model)

    default = cfg.llm.default_provider
    if default not in providers and providers:
        default = next(iter(providers))
        log.warning("llm.default_fallback", using=default)

    return LLMRouter(
        providers=providers,
        default_provider=default,
        models=models,
        offline_provider="ollama" if "ollama" in providers else None,
    )
