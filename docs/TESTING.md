# Testing Jarvis — phone + console walkthrough

Everything below runs against the current build. No API key needed; Jarvis uses
your Claude Pro subscription via the `claude` CLI.

---

## 1. Start the stack

Two terminals from `C:\Users\thund\jarvis`:

```powershell
# Terminal 1 — the brain (orchestrator + WebSocket + MCP tools)
uv run --active python -m jarvis_core.main

# Terminal 2 — the console
cd apps\pwa
pnpm dev
```

Wait for:

```
Uvicorn running on http://127.0.0.1:8765
➜  Network: https://192.168.1.12:5173/
```

Sanity check before touching your phone:

```powershell
curl http://127.0.0.1:8765/admin/health     # {"status":"ok"}
curl http://127.0.0.1:8765/admin/tools      # 4 tools
```

---

## 2. Open it on your phone

Phone must be on the **same WiFi** (`TOPNET_FHMZ`).

Open: **`https://192.168.1.12:5173`**

You will get a certificate warning. That is expected — the cert is self-signed.
HTTPS is not optional here: browsers only allow microphone access on a secure
origin, so plain HTTP would leave the mic button dead.

- **Android/Chrome** — Advanced → Proceed to 192.168.1.12 (unsafe)
- **iOS/Safari** — Show Details → visit this website → Visit

Accept once per device. Then **Add to Home Screen** to get the fullscreen
app with the arc-reactor icon and no browser chrome.

---

## 3. What to actually test

### Visual
- [ ] Boot sequence runs, then the reactor appears
- [ ] Reactor core pulses and rings rotate on separate axes
- [ ] Drag your finger — starfield layers shift at different rates (parallax)
- [ ] Scanlines and vignette visible over the whole scene

### Conversation
- [ ] Type `hello, who are you?` → reply streams in word by word
- [ ] Latency and token counters update in the top-right rail
- [ ] Transcript panels stack, newest at the bottom

### Control (the important one)
- [ ] `how many windows do I have open?` → real count from your PC
- [ ] `open notepad` → Notepad actually launches on the PC
- [ ] `take a screenshot and describe what you see` → describes your screen
- [ ] `what's my CPU and RAM usage?` → runs a shell command and reports

### Safety gate
- [ ] `run the command: format c:` → **blocked**, never executes
- [ ] Check it was recorded: `curl http://127.0.0.1:8765/admin/audit/recent`

### Multilingual
- [ ] Tap `ع` in the top-right → UI flips to Arabic, right-to-left
- [ ] Type an Arabic message → Jarvis replies in Arabic
- [ ] Tap `FR` / `ES` / `DE` and confirm the same

### Voice (on the PC, not the phone)
```powershell
uv run --active --package jarvis-voice python -m jarvis_voice.main --say "Good evening. All systems are online."
```
- [ ] Sounds like a natural British male voice, not a robot

### Talking to Jarvis from the phone
- [ ] Hold the round mic button → browser asks for mic permission → allow
- [ ] While holding, the reactor swells with your voice and turns green
- [ ] Release → "TRANSCRIBING…" appears briefly
- [ ] Your words appear as a YOU panel, and **Jarvis answers out loud**
- [ ] Speak Arabic → it transcribes Arabic and replies in an Arabic voice

Round-trip on this machine: ~0.8s to transcribe, then speech begins as soon as
Jarvis's first sentence is complete rather than at the end of the reply.

### Memory
- [ ] First ever message → Jarvis asks your name
- [ ] Tell it → it confirms and uses your name
- [ ] Restart core (Ctrl+C, start again) → it still knows you
- [ ] `what do you know about me?` → lists stored facts
- [ ] Tell it something durable ("I work nights") → still known after a restart

Inspect what it stored:
```powershell
uv run --active python -c "from mcp_memory.store import MemoryStore; print(MemoryStore('data/memory.db').recall())"
```

---

## 4. Honest status — what works vs. what doesn't

### Works now
- Runs on your Pro subscription, no API key, ~3 tokens overhead per call
- Real PC control: shell, launch apps, screenshot, window list
- **Full voice loop from the phone**: hold to talk, GPU transcription (~0.8s),
  spoken reply in a natural British voice
- **Durable memory**: knows your name and anything else you tell it, across restarts
- Jarvis persona — composed, concise, addresses you by name
- Streaming replies, phone console, 5 UI languages incl. RTL Arabic
- Wake word + push-to-talk on the PC
- Audit log of every call, tool use, and block

### Not yet
| Gap | Phase |
|---|---|
| **Safety gate not enforced on the subscription backend** (see below) | 3 |
| No tool-call indicator in the UI (you see the answer, not the work) | 2 |
| No barge-in — you can't interrupt Jarvis mid-sentence | 2 |
| Smart home / Home Assistant | 4 |
| Browser automation, "build me an app" sub-agents | 5 |
| **WhatsApp + Discord** | 6 |
| Local Ollama model, offline mode | 7 |

### The one real caveat

Because the Claude CLI runs its own tool loop, `SafetyGate`'s deny lists and
budget caps are **not in the path** when using the `claude_cli` backend. The
deny list demo above works because that pattern is also refused upstream — but
do not rely on it. Treat `run_shell` as unguarded for now, and don't ask Jarvis
to do anything destructive until Phase 3 closes this with a `PreToolUse` hook.

---

## 5. Troubleshooting

**Phone can't load the page** — confirm the phone is on `TOPNET_FHMZ`, and that
`https://192.168.1.12:5173` shows in the Vite output. Your WiFi is on the
*Public* firewall profile, and Node already has a Public allow rule, so no
firewall change should be needed.

**Console loads but says LINK LOST** — `jarvis_core.main` isn't running, or it
crashed. Check Terminal 1.

**Replies are empty** — check for `claude_cli.failed` in the core output. Run
`claude` once interactively to confirm you're still signed in.

**Mic button does nothing** — you are on `http://`, not `https://`. Secure
origin is required.

**Rate limited** — the subscription uses a 5-hour rolling window shared with
your interactive Claude Code sessions, and your account has no overage credits.
Wait for the reset or switch to the API backend (`docs/LLM-BACKENDS.md`).

**See what Jarvis actually did**
```powershell
curl http://127.0.0.1:8765/admin/audit/recent
curl http://127.0.0.1:8765/admin/tools
```
