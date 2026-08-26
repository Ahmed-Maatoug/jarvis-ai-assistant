# CLAUDE.md — instructions for Claude Code sessions in this repo

You are working on **Jarvis**, a personal AI assistant. Read `README.md` for the
big picture and `.claude/plans/in-a-new-project-gleaming-wave.md` (in the user's
home `.claude`) for the phased roadmap.

## Ground rules

- **Design decisions belong in ONE place per concept.** LLM policy in `apps/core/src/jarvis_core/llm/`. Safety in `apps/core/src/jarvis_core/safety/`. Never duplicate.
- **MCP is the only tool-plumbing protocol.** New capabilities = new MCP server under `services/`. Don't add ad-hoc REST endpoints for tool-like things.
- **LLM abstraction is sacred.** Do not use the Anthropic SDK directly outside `apps/core/src/jarvis_core/llm/anthropic_provider.py`. The orchestrator only talks to `LLMProvider`. This is what makes the Phase-7 Ollama swap trivial.
- **Safety gate is authoritative.** MCP servers don't filter — they execute. All allow/deny/confirm logic lives in `apps/core/src/jarvis_core/safety/`.
- **Prompt caching is mandatory** on every Anthropic call. Cache system + tools by default. Never send a call without `cache_control` on the stable prefix.
- **Cost tracking is mandatory.** Every LLM call writes to `data/audit.db`. This becomes billing metering post-Phase-7 (see `docs/MONETIZATION.md`).

## Workspace layout

Monorepo managed by `uv` (Python) + `pnpm` (JS). Root `pyproject.toml` lists members. Each subpackage has its own `pyproject.toml`.

- `apps/core` — orchestrator, LLM router, FastAPI, safety, session memory, MCP registry
- `apps/voice` — separate process for wake-VAD-STT-TTS pipeline (isolated so audio jitter doesn't hit core)
- `apps/hotkey` — tiny pynput daemon for global PTT
- `apps/pwa` — React PWA (Phase 2+)
- `services/mcp-*` — MCP tool servers, each independently runnable
- `packages/shared-py` — pydantic models shared across Python apps

## Running

- Bootstrap: `powershell -ExecutionPolicy Bypass -File scripts\install.ps1`
- CLI test harness: `uv run --package jarvis-core jarvis-cli`
- Full stack (core + voice + hotkey + discord): `uv run --with honcho honcho start`
- **Stop it with `powershell -File scripts\stop.ps1` first, every time.** honcho on
  Windows does not reap its process tree, so killing the supervisor leaves every
  child alive and the next start produces a second full set — two Discord bots
  answering, two voice loops speaking, two copies of Whisper filling the GPU.
- Just core (API only): `uv run --package jarvis-core python -m jarvis_core.main`

## Testing

- `uv run pytest` from repo root
- Voice pipeline is hard to unit test — cover it with integration tests that pipe WAV files through the STT + orchestrator

## When adding a new capability

1. Create `services/mcp-<name>/` following the shape of `mcp-pc-control`.
2. Add its risk metadata to `apps/core/src/jarvis_core/mcp/registry.py` (`_TOOL_META`).
3. Register in `config/jarvis.yaml` under `mcp.servers`.
4. Add its package to `[tool.uv.workspace]` in root `pyproject.toml`.
5. Run `uv sync`.
6. Update `docs/ADDING-A-SKILL.md` if the pattern changed.

## Don't

- Don't add auth, multi-tenant, or billing code yet — see `docs/MONETIZATION.md`.
- Don't add npm/pnpm dependencies to `apps/core` — Python-only.
- Don't skip the safety gate. Even for "read-only" tools, route through it.
- Don't hardcode paths — read from `config/jarvis.yaml` / `config/safety.yaml`.
