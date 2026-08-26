from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ANTHROPIC_API_KEY: str = ""
    JARVIS_CONFIG: str = "config/jarvis.yaml"
    JARVIS_SAFETY_CONFIG: str = "config/safety.yaml"
    JARVIS_HOST: str = "0.0.0.0"
    JARVIS_PORT: int = 8765
    JARVIS_LOG_LEVEL: str = "INFO"
    JARVIS_TLS: bool = True

    VOYAGE_API_KEY: str = ""
    HA_URL: str = ""
    HA_TOKEN: str = ""
    DISCORD_TOKEN: str = ""
    DISCORD_OWNER_ID: str = ""
    DISCORD_GUILD_ID: str = ""
    WHATSAPP_PHONE_ID: str = ""
    WHATSAPP_ACCESS_TOKEN: str = ""
    WHATSAPP_VERIFY_TOKEN: str = ""
    WHATSAPP_TO: str = ""


class ProviderConfig(BaseModel):
    model: str = ""
    coder_model: str = ""
    cheap_model: str = ""
    max_tokens: int = 4096
    prompt_caching: bool = True
    base_url: str = ""
    enabled: bool = True
    # claude_cli only
    cli_path: str = ""
    permission_mode: str = "acceptEdits"
    keep_builtin_tools: bool = False
    timeout_seconds: int = 300


class LLMConfig(BaseModel):
    default_provider: str = "anthropic"
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)


class WakeWordConfig(BaseModel):
    engine: str = "openwakeword"
    model_path: str = "config/wakewords/hey_jarvis.onnx"
    threshold: float = 0.5


class VADConfig(BaseModel):
    engine: str = "silero"
    aggressiveness: int = 3
    min_silence_ms: int = 700


class STTConfig(BaseModel):
    engine: str = "faster-whisper"
    model: str = "large-v3"
    device: str = "cuda"
    compute_type: str = "int8_float16"
    cpu_fallback_model: str = "small"
    language: str = "auto"
    # Languages you actually speak. Anything Whisper detects outside this
    # set is treated as a detection failure and retried in the default.
    allowed_languages: list[str] = Field(default_factory=lambda: ["en"])
    min_language_probability: float = 0.6
    default_language: str = "en"


class TTSConfig(BaseModel):
    engine: str = "edge"
    voice: str = ""
    fallback_engine: str = "none"
    engine_order: list[str] = Field(default_factory=lambda: ["edge", "kokoro", "piper"])
    edge_voice: str = "en-GB-RyanNeural"
    edge_rate: str = "+6%"
    edge_pitch: str = "-4Hz"
    edge_volume: str = "+8%"
    stream_sentences: bool = True
    # Empty = best native voice per language. Set to andrew/brian/william for
    # one voice identity across every language.
    consistent_voice: str = ""
    expressive: bool = True
    # Timbre shaping applied after synthesis. Left as a plain dict because the
    # shape belongs to voice/character.py, which owns what the knobs mean.
    character: dict | None = None


class VoiceConfig(BaseModel):
    wake_word: WakeWordConfig = Field(default_factory=WakeWordConfig)
    vad: VADConfig = Field(default_factory=VADConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)


class SessionConfig(BaseModel):
    rolling_window_turns: int = 12
    summarize_at_tokens: int = 40_000
    system_prompt: str = "You are Jarvis, a personal AI assistant."


class I18nConfig(BaseModel):
    default_locale: str = "en"
    supported_locales: list[str] = Field(default_factory=lambda: ["en"])


class MCPServerConfig(BaseModel):
    name: str
    command: str
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    autostart: bool = True


class MCPConfig(BaseModel):
    servers: list[MCPServerConfig] = Field(default_factory=list)


class APIConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8765
    cors_origins: list[str] = Field(default_factory=list)


class LoggingConfig(BaseModel):
    level: str = "INFO"
    format: str = "json"
    audit_db: str = "data/audit.db"


class JarvisConfig(BaseModel):
    llm: LLMConfig
    voice: VoiceConfig
    session: SessionConfig
    i18n: I18nConfig
    mcp: MCPConfig
    api: APIConfig
    logging: LoggingConfig


class SafetyShell(BaseModel):
    deny: list[str] = Field(default_factory=list)
    deny_path_prefixes: list[str] = Field(default_factory=list)
    confirm: list[str] = Field(default_factory=list)
    confirm_path_prefixes: list[str] = Field(default_factory=list)


class SafetyFilesystem(BaseModel):
    read_roots: list[str] = Field(default_factory=list)
    write_roots: list[str] = Field(default_factory=list)


class SafetyBudget(BaseModel):
    daily_usd: float = 10.0
    per_task_usd: float = 2.0
    confirm_over_usd: float = 0.5


class SafetyLoops(BaseModel):
    max_iterations_per_task: int = 30
    max_same_tool_calls: int = 8
    cooldown_after_failures: int = 3


class SafetyConfirmations(BaseModel):
    default_session_scope_seconds: int = 600


class SafetyConfig(BaseModel):
    shell: SafetyShell = Field(default_factory=SafetyShell)
    filesystem: SafetyFilesystem = Field(default_factory=SafetyFilesystem)
    budget: SafetyBudget = Field(default_factory=SafetyBudget)
    loops: SafetyLoops = Field(default_factory=SafetyLoops)
    confirmations: SafetyConfirmations = Field(default_factory=SafetyConfirmations)


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _export(env: Env) -> None:
    """Put the .env values where subprocesses can see them.

    pydantic-settings reads .env into this object and stops there, but MCP
    servers are separate processes that inherit os.environ — so a token sitting
    in .env was invisible to the server that needed it, and the server reported
    itself unconfigured while the file said otherwise.

    A real environment variable still wins: pydantic already resolved that
    precedence, and anything already set is left alone.
    """
    for name, value in env.model_dump().items():
        if isinstance(value, str) and value and not os.environ.get(name):
            os.environ[name] = value


def load() -> tuple[Env, JarvisConfig, SafetyConfig]:
    env = Env()
    _export(env)
    cfg_path = Path(env.JARVIS_CONFIG)
    safety_path = Path(env.JARVIS_SAFETY_CONFIG)
    if not cfg_path.exists():
        raise FileNotFoundError(f"Missing config: {cfg_path.resolve()}")
    if not safety_path.exists():
        raise FileNotFoundError(f"Missing safety config: {safety_path.resolve()}")
    cfg = JarvisConfig.model_validate(_load_yaml(cfg_path))
    safety = SafetyConfig.model_validate(_load_yaml(safety_path))
    return env, cfg, safety
