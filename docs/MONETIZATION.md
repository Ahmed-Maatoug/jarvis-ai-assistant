# Monetization notes

The user intends to potentially turn Jarvis into a subscription SaaS after the personal build stabilizes (post-Phase-7). This file tracks decisions that would be expensive to reverse later, so we avoid painting ourselves into a corner.

## Already SaaS-friendly (no work needed)

- **LLM provider abstraction** (`apps/core/src/jarvis_core/llm/base.py`) doubles as a tier gate: free tier → Ollama local; paid tier → Claude API pool.
- **MCP servers as capability catalog** — `Pro unlocks WhatsApp + browser + agentic coder` is a config change, not a rewrite.
- **Cost metering from day 1** — every LLM call writes `cost_usd` to `data/audit.db`. Becomes per-tenant billing metering.
- **YAML configs** (`jarvis.yaml`, `safety.yaml`) — trivially become per-tenant configs once accounts exist.
- **FastAPI + WebSocket** — same PWA later serves multi-tenant when hosted.

## Decisions to preserve

- **Keep the SQLite schemas Postgres-compatible.** No SQLite-only features (no `INSERT OR REPLACE`, no CTEs assuming SQLite's flexible typing). Use standard SQL. When we port, it's a mechanical migration.
- **Session ID everywhere.** Every audit row has `session_id`. Later this becomes `tenant_id`.
- **Don't hardcode paths in code.** All paths from config so per-tenant roots are trivial.
- **Env vars for secrets only.** Never bake customer-specific data into code.

## Deferred until monetization is a real goal

- **Auth** — Clerk or Auth0 in front of FastAPI. Add `Depends(current_user)` on every non-webhook endpoint.
- **Postgres migration** — `audit.db` and `memory.db` schemas port cleanly. Use `alembic` when we cross over.
- **Stripe** — billing metering via `/admin/budget/today` becomes usage records posted to Stripe.
- **License key / device-binding** — for a self-hosted paid tier, sign a JWT with device fingerprint at install time.
- **Landing site + marketing** — separate repo.
- **Multi-user session isolation** — memory queue, MCP registry, and API state all currently single-user. Wrap in a `Tenant` scope.

## Anti-patterns (do NOT do these because they hurt future SaaS)

- Don't store user files under `data/` — that's shared. Use `data/tenants/<id>/` when we get there, and today just avoid writing user data into `data/` at all except audit.
- Don't put customer info in log messages. Structured fields only, so we can PII-scrub later.
- Don't add "quick" hardcoded email/webhook targets. Route through config.

## Open questions (for later)

- Cloud-hosted vs. self-hosted licensing model? (Both, probably.)
- What's the free tier ceiling? (Suggest: Ollama-only, no messaging bridges, 100 tool calls/day.)
- Team plan / shared Jarvis instance for a small org? (Big scope change — treat as v2.)
