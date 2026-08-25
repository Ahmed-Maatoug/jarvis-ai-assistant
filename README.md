# Jarvis

Personal AI assistant. Hands-free voice conversation, real control of this PC, a holographic console you open on your phone. Runs on your Claude subscription; swaps to a local model when you're ready.

## Status

Phase 1 + 2 — LLM router with three interchangeable backends, safety gate,
`mcp-pc-control` (`run_shell`, `open_path`, `screenshot`, `list_windows`),
durable memory, live hands-free conversation with barge-in, and the
holographic console.

Full 7-phase roadmap is in `.claude/plans/in-a-new-project-gleaming-wave.md`.

## No API key required

Jarvis runs on your **Claude Pro/Max subscription** through the `claude` CLI —
a Pro plan does *not* include Anthropic API access, and this avoids paying twice.
Measured overhead is 3 input tokens per call. See [docs/LLM-BACKENDS.md](docs/LLM-BACKENDS.md).

## Quick start

```powershell
powershell -ExecutionPolicy Bypass -File start.ps1
```

Open **http://localhost:8765** on this PC, or the printed
**https://&lt;your-ip&gt;:8766** on your phone (accept the certificate once).

Tap the microphone once and just talk — it listens continuously, works out when
you've finished, replies out loud, and you can interrupt it mid-sentence.

Full detail in [docs/RUNNING.md](docs/RUNNING.md).
```

## Repo layout

```
apps/
  core/         orchestrator + LLM router + FastAPI + safety
  voice/        wake→VAD→STT→TTS (separate process)
  hotkey/       global push-to-talk
  pwa/          React PWA (Phase 2+)
services/
  mcp-pc-control/   MCP server: shell, open, screenshot
  mcp-filesystem/   scoped file access; roots.py is the whole security model
  mcp-network-scan/ house survey -> data/devices.yaml
  mcp-messaging/    Discord + WhatsApp, so Jarvis can reach you off-machine
  (one directory per capability; see CLAUDE.md for adding another)
packages/
  shared-py/    pydantic models shared across Python apps
config/
  jarvis.yaml   models, MCP registry, feature flags, locales
  safety.yaml   allowlist/denylist, budgets, confirmation rules
data/
  audit.db      append-only log of every LLM call + tool call + confirmation
scripts/
  install.ps1   one-shot bootstrap
```

## Design principles

- **LLM abstraction from day one** — `apps/core/src/jarvis_core/llm/base.py` defines a Protocol. Three backends (`claude_cli`, `anthropic`, `ollama`) implement it, so switching is one line of config.
- **MCP for tools** — every capability is an MCP server, reachable from any backend.
- **Safety gate is authoritative** — MCP servers execute; the gate decides. (Caveat: not yet in the loop on the `claude_cli` path — see [docs/LLM-BACKENDS.md](docs/LLM-BACKENDS.md).)
- **Speak while thinking** — replies are cut at sentence boundaries and synthesized in parallel, so speech starts ~1s in instead of after the full response.
- **Audit everything** — one row per LLM call, tool call, confirmation, safety block. Never truncated.

## Voice

Multi-engine, tried in order, first success wins:

| Engine | Quality | Offline | Setup |
|---|---|---|---|
| **edge** *(default)* | Natural neural, ~100 locales | ✗ | none — no API key |
| kokoro | Natural, local | ✓ | `pnpm`-free extra: `[kokoro]` |
| piper | Synthetic but tiny | ✓ | extra: `[piper]` |

Default voice is `en-GB-RyanNeural` — British, measured, reads as Jarvis. Whatever
language Whisper detects, the reply is spoken in a matching voice automatically.

## Console

`apps/pwa` is a PWA you open on your phone or tablet over LAN: a WebGL arc reactor
that reacts to your voice, parallax starfield, holographic transcript panels,
push-to-talk, and the confirmation gate as a full-screen prompt. Five UI languages
including RTL Arabic.

See [CLAUDE.md](./CLAUDE.md) for detailed guidance when working on this repo with Claude Code.
