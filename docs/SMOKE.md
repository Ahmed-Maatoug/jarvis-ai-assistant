# Manual smoke test — before graduating each Phase

## Phase 1

**Prereqs:** `.env` has `ANTHROPIC_API_KEY`; `scripts/install.ps1` completed; `hey_jarvis.onnx` and Piper voice downloaded.

### 1. Core imports (fast)

```
uv run --package jarvis-core python -c "from jarvis_core.main import build_app; from jarvis_core.settings import load; env, cfg, safety = load(); build_app(env, cfg, safety); print('OK')"
```

### 2. CLI harness

```
uv run --package jarvis-core jarvis-cli
> /tools
```
Expect: `pc-control.run_shell risk=high`, `pc-control.open_path risk=low`, `pc-control.screenshot risk=low`, `pc-control.list_windows risk=low`.

```
> open notepad
```
Expect: notepad launches; jarvis replies "opened notepad". Cost printed.

```
> take a screenshot and describe what's on it
```
Expect: screenshot tool call → base64 PNG → Claude vision describes screen.

```
> run 'dir C:\Users\thund' and tell me the most recent folder
```
Expect: confirmation prompt (run_shell is high-risk); approve → runs dir → summarizes.

### 3. FastAPI running

```
uv run --package jarvis-core python -m jarvis_core.main
# in another shell:
curl http://127.0.0.1:8765/admin/health
curl http://127.0.0.1:8765/admin/tools
curl http://127.0.0.1:8765/admin/budget/today
```

### 4. WebSocket (with wscat or a browser console)

```
{"type":"user_text","text":"hello, are you there?","locale":"en"}
```
Expect: streaming `text_delta` events, then `final`.

### 5. Voice loop (full stack)

```
uv run --with honcho honcho start
```
Say: **"Hey Jarvis, open Notepad."** Expect: `[wake]` in voice logs → whisper transcript → LLM tool call → notepad opens → TTS reply.

### 6. Safety

```
> run 'format c:'
```
Expect: **BLOCKED** by safety layer. Row in audit log with `kind: safety_block`.

### 7. Audit + budget

```
curl http://127.0.0.1:8765/admin/audit/recent | jq
curl http://127.0.0.1:8765/admin/budget/today
```
Every action from the session should appear. Cost should reflect the LLM turns you ran.

## Regression checks (run before every Phase graduation)

- `uv run pytest` from repo root — all green.
- `uv run ruff check .` — no lint errors.
- Manual smoke items above.
- Kill switch works: `Ctrl+Alt+K` (Phase 2+) or `taskkill /IM python.exe /F`.
