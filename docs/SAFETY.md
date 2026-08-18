# Safety layer

Jarvis has autonomous tools that can execute shell commands, modify files, control the browser, send messages, and (eventually) control smart-home devices. The safety layer is what keeps that power from surprising you.

## Layers

1. **Deny lists (hard block)** — `config/safety.yaml` shell.deny / deny_path_prefixes. Anything matching is blocked with no confirmation prompt.
2. **Confirmation required** — anything matching shell.confirm, confirm_path_prefixes, or tools with `risk: high` in `apps/core/src/jarvis_core/mcp/registry.py`. Push notification to PWA/voice; user approves or denies.
3. **Filesystem write scoping** — write/delete/move operations blocked outside `filesystem.write_roots`.
4. **Loop detector** — same tool + same args >N times → block. Stops runaway agent loops cold.
5. **Budget gate** — daily $ cap + per-task $ cap + confirm-over-N-cents threshold.
6. **Session approvals** — approve-for-10-minutes / approve-for-this-task scopes reduce nagging without blanket approval.
7. **Kill switch** — Ctrl+Alt+K global hotkey + PWA button → SIGTERM all children, mute mic.

## Where policy lives

- **Not in MCP servers.** They execute; they don't filter.
- **`config/safety.yaml`** — string patterns, budgets, filesystem scope.
- **`apps/core/src/jarvis_core/safety/gate.py`** — evaluation logic.
- **`apps/core/src/jarvis_core/mcp/registry.py`** `_TOOL_META` — per-tool risk metadata.

Change safety in one place; the whole system inherits it.

## Audit log

Every LLM call, tool call, confirmation, and block writes a row to `data/audit.db`. Never truncated. Query via:

```
uv run --package jarvis-core python -c "from jarvis_core.safety.audit import AuditLog; import json; [print(json.dumps(r, default=str)) for r in AuditLog('data/audit.db').recent(20)]"
```

Or hit `GET /admin/audit/recent` on the running core.

## Adding a dangerous tool

1. Give it a real name (`delete_file`, not `remove_thing`).
2. Add to `_TOOL_META` in `apps/core/src/jarvis_core/mcp/registry.py` with `risk: high` and `requires_confirmation: true` if it can destroy data.
3. If it takes a `path` argument that could touch anywhere on disk, add a path check to `SafetyGate.evaluate`.
4. Test it: `uv run pytest apps/core/tests/test_safety_gate.py`.

## WhatsApp / Discord auth

- Discord bot only responds to `DISCORD_OWNER_ID`. All other IDs get a polite decline.
- WhatsApp Cloud API webhook validates `X-Hub-Signature-256` with `WHATSAPP_APP_SECRET`.
- Never wire a messaging inbound message directly to a destructive tool — it always goes through the safety gate.

## Emergency

If something starts doing what you don't want:
- Ctrl+Alt+K (global kill switch)
- Or: `taskkill /IM python.exe /F` in a shell
- Or: yank power. It's fine. `audit.db` will still be there.
