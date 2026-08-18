# LLM backends — and why Jarvis defaults to your subscription

## The thing that trips everyone up

**A Claude Pro/Max subscription and the Anthropic developer API are separate
products with separate billing.** Your Pro plan does *not* include API access.

- `claude.ai` Pro/Max — the chat app, and the `claude` CLI. Flat monthly fee,
  usage governed by rolling rate limits.
- `console.anthropic.com` — the developer API. Pay-as-you-go credits bought
  separately, billed per token. An `ANTHROPIC_API_KEY` comes from here.

Putting an API key in `.env` therefore costs money *on top of* your Pro plan.

## What Jarvis does instead

The `claude` CLI is already signed in to your subscription. In headless mode it
emits a JSON event stream that maps onto the same `StreamEvent` model our
Anthropic provider produces — so it works as a transport, not a workaround.

Measured overhead with a custom system prompt and built-in tools stripped:

```
input: 3 tokens    cache_creation: 0    output: 6 tokens
```

That is effectively free. `claude_cli` is the default provider in
`config/jarvis.yaml`.

## The three backends

| Provider | Auth | Cost | Tool loop owner | Use when |
|---|---|---|---|---|
| `claude_cli` *(default)* | Pro/Max subscription | Included in your plan | Claude CLI | Always, unless you need the API |
| `anthropic` | `ANTHROPIC_API_KEY` | Per token | Jarvis orchestrator | You bought API credits and want the safety gate in the loop |
| `ollama` | none | Free | Jarvis orchestrator | Offline / fully private (Phase 7) |

All three implement the same `LLMProvider` protocol in
[`llm/base.py`](../apps/core/src/jarvis_core/llm/base.py), so switching is a
one-line config change:

```yaml
llm:
  default_provider: claude_cli   # or: anthropic | ollama
```

Providers that can't initialise are skipped with a log line rather than
crashing, so an empty `ANTHROPIC_API_KEY` is fine.

## How the CLI path reaches Jarvis's tools

`claude_cli` differs from the other two in one important way: **the CLI runs its
own tool loop**. So Jarvis:

1. renders `config/jarvis.yaml`'s MCP servers into `data/mcp-servers.json`,
   resolving relative commands (`.venv/Scripts/python.exe`) to absolute paths
   because the CLI spawns them from its own working directory;
2. passes that with `--mcp-config` + `--strict-mcp-config`;
3. strips every built-in tool (`Bash`, `Read`, `Write`, …) with
   `--disallowedTools`, so the only reachable tools are Jarvis's;
4. allowlists Jarvis's servers with `--allowedTools mcp__<server>` — there is no
   human at the CLI to answer permission prompts, so without this every tool
   call is denied and Jarvis silently reports failure.

Conversation state lives CLI-side: a UUID is allocated on turn one
(`--session-id`) and reused after (`--resume`), which keeps its prompt cache warm.

### Known gap

Because the CLI owns the loop, `SafetyGate` is not currently in the path for
tools invoked through `claude_cli` — its deny lists, budget caps, and loop
detector apply on the `anthropic` path today. Closing this means a `PreToolUse`
hook that calls back into the gate. **Until then, treat `mcp-pc-control`'s
`run_shell` as unguarded on the CLI path.** Tracked as the first task of Phase 3.

## Rate limits

The CLI reports subscription limits inline. Yours showed:

```
rateLimitType: five_hour    overageStatus: rejected ("out_of_credits")
```

So heavy Jarvis use draws down the same 5-hour window as your interactive Claude
Code sessions, and there is no paid overage configured to spill into. If you hit
the ceiling mid-session, either wait for the reset or switch
`default_provider` to `anthropic` with purchased credits.

## Switching to the API later

1. Buy credits at `console.anthropic.com` → Billing.
2. Create a key → API keys.
3. Put it in `.env` as `ANTHROPIC_API_KEY=sk-ant-…`.
4. Set `default_provider: anthropic`.

You get the full safety gate in the loop, at per-token cost.
