# Speed, and getting on with things

## Measured

| | Before | After |
|---|---|---|
| "What time is it" | 3,454 ms | **7 ms** |
| "Open notepad" (first time) | ~1,800 ms | **146 ms** |
| "Open notepad" (repeat, incl. speech) | ~2,600 ms | **95 ms** |
| Screenshot capture | 1,420 ms | **60 ms** |
| First question after startup | 9,600 ms | **1,900 ms** |

## How

### The fast path

`apps/core/src/jarvis_core/fastpath.py` answers the commands you say most often
without involving a model at all. Clock, launching an app, volume and media
keys, locking the screen — matched with a regex and executed directly against
the already-running tool servers.

It is deliberately narrow, because this path bypasses the model's judgement
entirely:

- Apps come from an **allowlist**. "Open notepad" works; "open evil.exe" falls
  through to the model rather than launching anything.
- Anything with room for interpretation falls through. "Open my quarterly report
  and summarise it" is not a launch command, and is treated as one only if you
  are careless about matching.
- A fast wrong answer is worse than a slow right one, so ambiguity always loses.

Matching costs ~0.2 ms, so the fall-through case adds nothing measurable.

To add a command, extend `_APPS` or add a pattern in `match()`. Keep it
unambiguous and non-destructive; anything else belongs with the model.

### Speech that starts sooner

Three separate changes:

1. **Speak on the first clause.** Waiting for a full sentence puts dead air at
   the start of every reply, which is exactly where a pause is most noticeable.
   The opening fragment now cuts at a comma or semicolon — speech starts after
   ~27 characters instead of ~90. Later chunks still use sentence boundaries,
   where the longer span gives better prosody and there is no silence to cover.
2. **Cache short phrases.** "Opening notepad", "Volume up" and friends recur
   constantly and each cost a ~1.2s network round trip. Repeats are now instant.
   Long text isn't cached — it rarely repeats and would evict the phrases that do.
3. **Warm everything at startup** — the speech connection, the Whisper model and
   the model process — so the first question isn't the slow one.

### The model process stays alive

Every turn used to spawn a fresh `claude.exe` (~2.9s) and respawn the tool
servers behind it (~2s more). One process now serves the whole conversation over
streaming JSON on stdin, and the tool servers stay warm with it.

## Background tasks

Some work shouldn't happen in a conversational turn. Holding the voice channel
open for two minutes while Jarvis researches something makes it feel stuck.

`start_task` hands the job to a separate agent with a longer leash (40 turns,
15 minute ceiling, up to 3 at once). You get an acknowledgement immediately, the
agent works on its own, and **the result is announced unprompted when it lands** —
spoken in the same voice as a normal reply.

```
you    → "research MCP and write a summary to data/mcp-note.txt"
jarvis → "Delegated, Ahmed. A background agent is handling it."      (10s)
         ...
jarvis → "Finished MCP summary to file. I researched the Model
          Context Protocol and wrote a three-sentence summary..."     (42s, unprompted)
```

The persona is told to delegate only genuinely long work — delegating something
trivial just adds latency — and never to claim a job is finished in the same
breath as starting it.

Background agents get the same tools as Jarvis **except** `start_task` itself.
That recursion has no natural floor.

Inspect them:

```powershell
uv run --active python -c "from mcp_tasks.store import TaskStore; print(TaskStore('data/tasks.db').list())"
```

## The safety gate is now closed

Previously the CLI ran its own tool loop, so `SafetyGate`'s deny rules never
applied on the subscription backend and `run_shell` was effectively unguarded.
That gap is fixed.

`scripts/safety_hook.py` runs as a `PreToolUse` hook before **every** tool call,
including calls made by background agents. It refuses irreversible operations
(`format`, `diskpart`, `rm -rf /`, `vssadmin delete`, registry deletion under
HKLM, shutdown) and anything touching protected paths from `config/safety.yaml`.

Design notes worth keeping:

- **Dependency-free and self-contained.** It reads `safety.yaml` directly rather
  than importing `jarvis_core`, so it starts in milliseconds and can't be broken
  by an unrelated change. It's on the critical path of every tool call.
- **It fails open, loudly.** A crashing hook must not make Jarvis unusable, but
  every decision — including a failure to decide — is written to
  `logs/safety-hook.jsonl`.

Check what it's been doing:

```powershell
Get-Content logs\safety-hook.jsonl -Tail 20
```

### Still worth knowing

The hook enforces *deny*, not *confirm*. Entries under `shell.confirm` in
`safety.yaml` (like `pip install`) currently pass through. Routing those to a
confirmation prompt on your phone is the natural next step.
