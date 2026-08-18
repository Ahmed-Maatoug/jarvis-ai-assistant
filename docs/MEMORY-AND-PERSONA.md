# Memory and persona

## How Jarvis remembers you

Facts live in `data/memory.db` (SQLite). They survive restarts, reboots, and
reinstalls of everything else.

Two layers work together:

1. **Durable facts** — `mcp-memory` exposes `remember`, `recall`,
   `search_memory`, `forget`. Jarvis calls these itself when you tell it
   something worth keeping.
2. **Conversation continuity** — the Claude CLI's session id is stored too, so
   restarting `jarvis-core` resumes the same conversation rather than starting a
   blank one.

### Why facts are injected, not fetched

Known facts are folded into the *system prompt* at the start of every turn
(`jarvis_core/persona.py`) instead of leaving Jarvis to call `recall`. That
removes a tool round-trip from every single turn, and means Jarvis greets you by
name immediately rather than looking you up first. The block is marked
cacheable, so the stable prefix keeps hitting the prompt cache.

The prompt also states the facts are established and must not be asked for
again — otherwise the model tends to re-confirm things it already knows.

### First run

With an empty database the prompt says Jarvis has not met you and instructs it
to ask for your name and store it under `user_name`. Once stored, that branch
never fires again.

Inspect or edit memory directly:

```powershell
# what does it know?
uv run --active python -c "from mcp_memory.store import MemoryStore; print(MemoryStore('data/memory.db').recall())"

# forget something
uv run --active python -c "from mcp_memory.store import MemoryStore; print(MemoryStore('data/memory.db').forget('user_name'))"

# start completely fresh
del data\memory.db
```

Deleting `memory.db` also clears the stored session id, so Jarvis begins a new
conversation and re-introduces itself.

## The persona

Defined in `config/jarvis.yaml` under `session.system_prompt`. Edit it there;
nothing is hardcoded.

It is written for a voice-first assistant, which drives most of the choices:

- **Two or three sentences by default.** Long replies are painful when spoken.
- **No markdown, no bullets, no emoji.** These are noise once read aloud.
- **Numbers spoken naturally** — "about four gigabytes free", not "4.0GB".
- **British, composed, dry.** Warmth shows through competence, not compliments.
- **Address by name**, with "sir" occasionally rather than constantly.
- **Act rather than explain.** Prefer running the tool over describing how to.

### Tuning it

Make it warmer, terser, funnier, or more formal by editing that block —
no restart of anything but `jarvis-core` required.

If replies feel too long when spoken, tighten the "How you speak" section
first; that has more effect than anything else.

Voice character is separate, in `voice.tts`:

```yaml
edge_voice: en-GB-RyanNeural   # try en-GB-ThomasNeural for crisper
edge_rate: "+4%"               # pace
edge_pitch: "-2Hz"             # lower reads as more composed
```

## Performance

Measured on this machine after the latency work:

| | Before | After |
|---|---|---|
| First question after startup | 9.6s | **1.9s** |
| Follow-up question | ~4.5s | **1.8s** |
| Screenshot (capture only) | 1.42s | **0.06s** |
| Screenshot payload | 1,062,994 chars of *text* | 116KB as an *image* |
| Screenshot question, end to end | broken | 5.3s |

Four things got it there:

1. **The model process stays alive.** Previously every turn spawned a fresh
   `claude.exe` — about 2.9s of pure startup, plus re-spawning both MCP servers
   behind it. Now one process serves the whole conversation over streaming JSON
   on stdin, and the MCP servers stay warm with it.
2. **Screenshots are images again.** The tool returned a base64 `data:` URI as
   *text*, so the model read a quarter-million tokens of characters instead of
   looking at a picture. It now returns a proper image block, encoded as JPEG
   and downscaled to 1280px.
3. **Everything slow is warmed at startup** — the speech websocket, the Whisper
   model, and the model process — so the first question isn't the slow one.
4. **Lazy imports in the MCP server.** `mss`, `PIL` and `pygetwindow` cost ~2s
   at module scope and were paid on every server spawn.

What's left: a screenshot question is ~5s, and most of that is the model
actually looking at the image. Plain questions are ~1.8s, of which roughly 1.4s
is the model itself.

### Tuning the voice

In `config/jarvis.yaml` under `voice.tts`:

```yaml
edge_voice: en-GB-RyanNeural   # en-GB-ThomasNeural is crisper
                               # en-GB-OliverNeural is warmer
edge_rate: "+6%"               # pace
edge_pitch: "-4Hz"             # lower = calmer, more authoritative
edge_volume: "+8%"             # carries better on a phone speaker
```

Restart core after changing these. If speech feels choppy between sentences,
raise `MIN_CHUNK_CHARS` in `packages/shared-py/src/jarvis_shared/speech_text.py`
so it waits for slightly longer phrases before speaking.

## Speech pipeline

```
phone mic ──▶ MediaRecorder ──▶ POST /api/stt ──▶ Whisper (GPU) ──▶ text
                                                                      │
                                                                      ▼
                                                            orchestrator + tools
                                                                      │
   phone speaker ◀── ordered queue ◀── WS "audio" ◀── Edge TTS ◀── sentences
```

Transcription is server-side rather than in-browser because the Web Speech API
is unavailable on iOS Safari and weak outside English; Whisper covers ~100
languages and detects which one you spoke, so Jarvis answers in that language
with a matching voice.

Sentences are synthesized concurrently as they complete, so clips can arrive out
of order — the client holds late arrivals and plays strictly in sequence.
Speech therefore starts after the first sentence, not the last.

Measured on this machine (RTX 3060, `small` model): **~0.8s** to transcribe a
short utterance. On CPU the same call takes ~6.9s, so the GPU path matters.

### If GPU is unavailable

`stt.py` probes CUDA with a real warmup inference at load time — constructing the
model succeeds even when cuBLAS is missing, so the failure only appears on the
first true transcription. On failure it falls back to CPU and logs
`stt.gpu_unavailable`. To restore GPU:

```powershell
uv pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
```

Those ship their DLLs inside `site-packages`, which Windows does not search, so
`stt.py` prepends the directories to `PATH` before importing faster-whisper.
`os.add_dll_directory` alone is not sufficient — ctranslate2 resolves cuBLAS
lazily with a plain `LoadLibrary`, which only consults `PATH`.

### Better accuracy

`config/jarvis.yaml` uses the `small` model for fast first-run. Your 3060 has
headroom for `large-v3` at `int8_float16` (~3GB VRAM), which is noticeably
better for Arabic:

```yaml
voice:
  stt:
    model: large-v3
```

First use then downloads ~3GB.
