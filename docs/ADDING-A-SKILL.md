# Adding a new capability

Every Jarvis capability = one MCP server under `services/`. Add one by following the shape of `services/mcp-pc-control`.

## Steps

1. **Scaffold the package**

   ```
   services/mcp-<name>/
   ├── pyproject.toml
   └── src/mcp_<name>/
       ├── __init__.py
       └── server.py
   ```

2. **Write the server** — declare tools in `list_tools()`, dispatch in `call_tool()`. See `services/mcp-pc-control/src/mcp_pc_control/server.py` for a working example.

3. **Add risk metadata** — `apps/core/src/jarvis_core/mcp/registry.py`, `_TOOL_META` dict. If a tool can destroy data or spend money, tag `risk: "high"` and `requires_confirmation: True`.

4. **Register it** — add to `config/jarvis.yaml` under `mcp.servers`:

   ```yaml
   - name: my-capability
     command: uv
     args: ["run", "--package", "mcp-my-capability", "python", "-m", "mcp_my_capability.server"]
     autostart: true
   ```

5. **Add to workspace** — `pyproject.toml` at repo root, `[tool.uv.workspace] members`.

6. **Sync + run** — `uv sync && uv run --package jarvis-core jarvis-cli`. Type `/tools` in the CLI to verify it registered.

## Design guidance

- **MCP servers execute; they do not filter.** All allow/deny/confirm logic is in the safety gate. Adding shell command validation inside your MCP server is a bug.
- **Return structured errors** in tool output when things fail (e.g., `[error: file not found]`) — the LLM can recover from clear messages.
- **Keep tool descriptions crisp and imperative** — this is what the LLM sees when deciding whether to call your tool.
- **Cache the tool list** — as long as your tool set is stable, prompt caching kicks in.
- **Idempotency helps.** If your tool could be called twice by an agent that lost track, ensure the second call is safe.
