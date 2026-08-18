# Architecture

## Processes

```
jarvis-core         (Python, asyncio, FastAPI + WebSocket + orchestrator)
jarvis-voice        (Python, separate process, wake→VAD→STT→TTS)
jarvis-hotkey       (Python, tiny, pynput global hotkey daemon)
mcp-pc-control      (Python, MCP server, spawned by core over stdio)
```

All processes managed by `honcho` in dev (`Procfile`), by `nssm` Windows Service in prod (Phase 7).

## Communication

- Core ↔ Voice: WebSocket (voice acts as a client of core's `/ws`).
- Core ↔ PWA: WebSocket over LAN (Phase 2+).
- Core ↔ MCP servers: stdio (standard MCP transport).
- Core ↔ Discord/WhatsApp: HTTPS webhooks + long-poll bot connections (Phase 6).

## Key modules

- `jarvis_core.orchestrator` — the conversation loop. LLM → tool → LLM until end_turn. Applies safety gate before every tool call. Writes to audit log.
- `jarvis_core.llm.base` — provider Protocol. `LLMProvider.stream()` returns normalized `StreamEvent`s.
- `jarvis_core.llm.anthropic_provider` — Anthropic implementation with prompt caching.
- `jarvis_core.llm.ollama_provider` — stub for Phase 7.
- `jarvis_core.llm.router` — decides which provider + model per task kind.
- `jarvis_core.mcp.registry` — spawns MCP subprocesses, aggregates their tools, dispatches calls.
- `jarvis_core.safety.gate` — the sole allow/deny/confirm authority.
- `jarvis_core.safety.audit` — append-only SQLite log.
- `jarvis_core.session.memory` — rolling window; Phase 3 adds summarization + vector recall.

## Data

- `data/audit.db` — every LLM call, tool call, confirmation, safety block. Append-only. Also the billing meter.
- `data/memory.db` — sqlite-vec knowledge base (Phase 3).
- `data/devices.yaml` — canonical LAN device inventory (Phase 4).
- `data/sessions/` — per-session context snapshots.

## Config

- `config/jarvis.yaml` — models, MCP registry, feature flags, locales.
- `config/safety.yaml` — allowlists, denylists, budgets, confirmation rules.
- `.env` — secrets only.

## Stream event model

Provider-agnostic events emitted by `LLMProvider.stream()`:

- `TextDelta{text}`
- `ToolUseStart{id, name}`
- `ToolUseInput{id, partial_json}` (streamed input JSON deltas)
- `ToolUseEnd{id, input}` (fully parsed args)
- `Usage{input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens}`
- `Stop{reason}` — `end_turn` / `tool_use` / `max_tokens` / `stop_sequence` / `error`

Both Anthropic SSE and Ollama chunk streams normalize into this shape. The orchestrator never sees provider-specific event types.
