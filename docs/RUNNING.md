# Running JARVIS

## One command

```powershell
cd C:\Users\thund\jarvis
powershell -ExecutionPolicy Bypass -File start.ps1
```

It prints:

```
==========================================================
  JARVIS is running
==========================================================
  On this PC :  http://localhost:8765
  On phone   :  https://192.168.1.12:8766
               (accept the certificate warning once)
==========================================================
```

There is no second server. The console, the API, the WebSocket and speech all
come from the same process.

## Why two addresses

Browsers only allow microphone access on a "secure context". `http://localhost`
counts as one by specification, so **on this PC plain HTTP works perfectly** —
no certificate, no warnings, service worker and PWA install both fine.

A phone is not localhost, so it needs HTTPS, and no public CA will issue a
certificate for a private LAN IP. So the HTTPS port uses a self-signed
certificate generated on first run. You accept the warning once per device.

Trade-off worth knowing: Chrome refuses to register a service worker on a
certificate it doesn't trust, so on the phone you lose offline caching and
"install to home screen" — but the app itself, including microphone and voice,
works normally.

## Talking to it

Tap the round microphone button once. That enables **live conversation**: the
mic stays open and you simply talk.

- It calibrates to your room for about a second, then listens.
- Start talking and it detects speech; stop and after a short pause it submits.
- You never hold a button — it works out where your sentences end.
- **You can interrupt.** Talk over Jarvis and he stops mid-sentence, the way a
  person would.

Tap the button again to stop listening. The text box always works too.

The panel on the left shows what he's actually doing — each tool call appears as
it happens, so you can see the work, not just the answer.

## Everything is logged

`data/audit.db` records every model call, tool call, confirmation and safety
block, with token counts and cost. It is append-only and never truncated.

```powershell
curl http://localhost:8765/admin/audit/recent
curl http://localhost:8765/admin/tools
curl http://localhost:8765/admin/budget/today
```

Facts he remembers about you live in `data/memory.db`:

```powershell
uv run --active python -c "from mcp_memory.store import MemoryStore; print(MemoryStore('data/memory.db').recall())"
```

## Troubleshooting

**"LINK LOST" in the corner** — core isn't running, or it crashed. Check the
terminal you started it in.

**Microphone button does nothing** — you're on the HTTP address from a device
that isn't this PC. Use the `https://` address on the phone.

**Phone can't reach it** — confirm the same WiFi (`TOPNET_FHMZ`) and that you
used the `https://` URL with port **8766**, not 8765.

**It hears the room, not you** — it calibrates during the first second after you
enable live mode. Enable it while the room is quiet. Sensitivity constants are
at the top of `apps/pwa/src/hooks/useConversation.ts`.

**Replies are slow on tool questions** — a question that needs a tool spends
most of its time in the model and the tool, not in speech. Simple replies start
speaking in about a second.

**After changing the console's code** — rebuild it, then restart core:

```powershell
cd apps\pwa; pnpm build; cd ..\..
```

## Development

If you're editing the console and want hot reload, run the dev server as well:

```powershell
cd apps\pwa
pnpm dev          # http://localhost:5173
```

Core must still be running; the dev server proxies `/ws`, `/api` and `/admin` to
it. Use the dev server's **http://localhost** address — the same secure-context
rule applies, and its self-signed HTTPS will break the WebSocket.
