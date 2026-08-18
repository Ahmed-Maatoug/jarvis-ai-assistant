"""Claude CLI provider — runs Jarvis on a Claude Pro/Max **subscription**, no API key.

Why this exists
---------------
A claude.ai Pro/Max subscription and the Anthropic developer API are separate
products with separate billing. A Pro plan does NOT grant API access. But the
`claude` CLI authenticates against the subscription, and its headless mode
(`claude -p`) speaks a JSON event stream that maps cleanly onto our normalized
`StreamEvent` model.

With a custom `--system-prompt` and the built-in tools stripped, the per-call
overhead is ~3 input tokens (measured), so this is not a hack — it is a lean
transport that happens to bill against the subscription instead of API credits.

Tool loop ownership
-------------------
Unlike `AnthropicProvider` (where the Jarvis orchestrator drives the
LLM->tool->LLM loop), the CLI owns its own tool loop. We inject Jarvis's MCP
servers via `--mcp-config` so the model reaches the same capabilities, and we
strip every built-in tool so the only reachable tools are Jarvis's. Safety is
enforced by a PreToolUse hook that calls back into `SafetyGate` (see
`safety/hook_server.py`); `permission_mode` controls the fallback posture.

Session continuity
------------------
The CLI persists conversation state itself. We allocate a UUID up front and
pass `--session-id` on the first turn, then `--resume` on later turns, which
lets the CLI keep its own prompt cache warm across a conversation.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any, AsyncIterator

from jarvis_shared import (
    ProviderCaps,
    Role,
    Stop,
    StreamEvent,
    TextDelta,
    ToolUseEnd,
    ToolUseResult,
    ToolUseStart,
    Usage,
)

from .. import logging as jlog
from .base import LLMProvider, StreamContext

log = jlog.get(__name__)

# Claude Code ships these; Jarvis supplies its own equivalents over MCP, so we
# strip them to keep the tool surface (and the safety story) in one place.
# WebSearch and WebFetch are deliberately absent: Jarvis needs to look up real
# prices and specifications, and guessing at them is worse than useless. They
# are read-only and carry none of the risk that the file and shell tools do.
_BUILTIN_TOOLS = [
    "Bash",
    "Read",
    "Write",
    "Edit",
    "Glob",
    "Grep",
    "Task",
    "TodoWrite",
    "NotebookEdit",
    "BashOutput",
    "KillShell",
]


# asyncio's StreamReader defaults to a 64KB line limit, and a single event
# carrying a screenshot is far larger than that. Exceeding it raised ValueError
# mid-turn, which truncated the reply and left the rest of it to surface during
# the *next* turn.
_STREAM_LIMIT = 32 * 1024 * 1024


def _build_hook_settings() -> str:
    """Inline settings JSON registering the PreToolUse safety hook.

    Passed as a literal string rather than a file so there is no settings file
    on disk that could drift out of sync with the running code.
    """
    hook = Path("scripts/safety_hook.py").resolve()
    if not hook.exists():
        log.warning("safety_hook.missing", expected=str(hook))
        return ""
    python = Path(sys.executable).resolve()
    return json.dumps(
        {
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "*",
                        "hooks": [{"type": "command", "command": f'"{python}" "{hook}"'}],
                    }
                ]
            }
        }
    )


class ClaudeCLINotFound(RuntimeError):
    pass


def resolve_cli(explicit: str | None = None) -> str:
    """Find the real Claude binary, preferring it over any shell shim.

    On Windows `claude` on PATH is `claude.CMD`, a batch wrapper. Batch files
    are parsed by cmd.exe, which mangles arguments containing newlines — our
    system prompt is a multi-line YAML block, so every flag after it was being
    silently dropped and the CLI fell back to plain-text output. Invoking the
    native executable goes straight through CreateProcess and passes arguments
    through verbatim.
    """
    if explicit:
        return explicit

    found = shutil.which("claude")
    if found:
        shim = Path(found)
        # npm layout: <prefix>/claude.CMD -> <prefix>/node_modules/.../bin/claude.exe
        native = (
            shim.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        )
        if native.exists():
            return str(native)
        if shim.suffix.lower() not in {".cmd", ".bat", ".ps1"}:
            return str(shim)
        log.warning("claude_cli.shim_only", shim=str(shim))
        return str(shim)

    raise ClaudeCLINotFound(
        "`claude` CLI not found on PATH. Install with: npm install -g @anthropic-ai/claude-code"
    )


class ClaudeCLIProvider(LLMProvider):
    name = "claude_cli"

    def __init__(
        self,
        *,
        model: str = "sonnet",
        cli_path: str | None = None,
        mcp_config_path: str | Path | None = None,
        mcp_server_names: list[str] | None = None,
        permission_mode: str = "acceptEdits",
        keep_builtin_tools: bool = False,
        cwd: str | Path | None = None,
        timeout_seconds: int = 300,
        memory_db: str | Path | None = None,
        persistent: bool = True,
    ) -> None:
        self._hook_settings = _build_hook_settings()
        self._persistent = persistent
        self._proc: asyncio.subprocess.Process | None = None
        self._proc_system: str | None = None
        self._turn_lock = asyncio.Lock()
        self._stderr_task: asyncio.Task | None = None
        self._cli = resolve_cli(cli_path)
        self._memory_db = str(memory_db) if memory_db else None
        self._model = model
        self._mcp_config_path = Path(mcp_config_path) if mcp_config_path else None
        self._mcp_server_names = list(mcp_server_names or [])
        self._permission_mode = permission_mode
        self._keep_builtin_tools = keep_builtin_tools
        self._cwd = str(cwd) if cwd else None
        self._timeout = timeout_seconds
        # Resuming the CLI's own session across restarts is what makes the
        # conversation survive stopping and starting jarvis-core.
        self._session_id: str | None = self._load_session()
        # Tracked separately from _session_id: _build_argv assigns a new id
        # before the run starts, so comparing against it would mask the fact
        # that nothing has been written to disk yet.
        self._persisted_session: str | None = self._session_id

    def _store(self):
        if not self._memory_db:
            return None
        try:
            from mcp_memory.store import MemoryStore

            return MemoryStore(self._memory_db)
        except Exception:  # noqa: BLE001
            return None

    def _load_session(self) -> str | None:
        store = self._store()
        if store is None:
            return None
        try:
            sid = store.load_session(self.name)
            if sid:
                log.info("claude_cli.session_restored", session_id=sid[:8])
            return sid
        except Exception:  # noqa: BLE001
            return None

    def _save_session(self, session_id: str) -> None:
        store = self._store()
        if store is None:
            return
        try:
            store.save_session(self.name, session_id)
        except Exception:  # noqa: BLE001
            pass

    # --- LLMProvider ---

    @property
    def capabilities(self) -> ProviderCaps:
        return ProviderCaps(vision=True, tool_use="strong", caching=True, max_ctx=200_000, streaming=True)

    def count_tokens(self, ctx: StreamContext) -> int:
        approx = sum(len(m.content) if isinstance(m.content, str) else len(json.dumps(m.content)) for m in ctx.messages)
        return int(approx / 3.5)

    def estimate_cost_usd(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
        # Billed against the subscription, not metered per call. We still record
        # the CLI's reported would-be cost in audit rows for usage visibility;
        # this returns 0 so budget gates don't fire on subscription usage.
        return 0.0

    def reset_session(self) -> None:
        """Drop CLI-side conversation state. Call when starting a fresh topic."""
        self._session_id = None
        self._persisted_session = None

    # --- internals ---

    def _build_argv(self, prompt: str, system: str, *, persistent: bool = False) -> list[str]:
        argv = [self._cli, "-p"]
        if persistent:
            # Turns arrive on stdin instead of argv, so one process serves the
            # whole conversation. That removes ~2.9s of process startup per turn
            # and, just as importantly, keeps the MCP servers warm between turns.
            argv += ["--input-format", "stream-json"]
        else:
            argv += [prompt]
        argv += [
            "--system-prompt",
            system,
            "--output-format",
            "stream-json",
            "--include-partial-messages",
            "--verbose",
            "--model",
            self._model,
            "--disable-slash-commands",
            "--setting-sources",
            "",
            "--permission-mode",
            self._permission_mode,
        ]

        if self._mcp_config_path and self._mcp_config_path.exists():
            argv += ["--mcp-config", str(self._mcp_config_path), "--strict-mcp-config"]
        else:
            argv += ["--strict-mcp-config"]

        if not self._keep_builtin_tools:
            argv += ["--disallowedTools", *_BUILTIN_TOOLS]

        # There is no human at the CLI to answer its permission prompts, so
        # Jarvis's own MCP servers are allowlisted wholesale and SafetyGate
        # remains the thing that actually decides what runs.
        if self._mcp_server_names:
            argv += [
                "--allowedTools",
                *(f"mcp__{name}" for name in self._mcp_server_names),
                "WebSearch",
                "WebFetch",
            ]

        # The CLI owns its tool loop, so the orchestrator's SafetyGate never
        # sees these calls. A PreToolUse hook is the seam where the deny rules
        # can still be enforced.
        if self._hook_settings:
            argv += ["--settings", self._hook_settings]

        if self._session_id:
            argv += ["--resume", self._session_id]
        else:
            self._session_id = str(uuid.uuid4())
            argv += ["--session-id", self._session_id]

        return argv

    @staticmethod
    def _latest_user_text(ctx: StreamContext) -> str:
        for m in reversed(ctx.messages):
            if m.role == Role.user:
                if isinstance(m.content, str):
                    return m.content
                parts = [b.get("text", "") for b in m.content if isinstance(b, dict) and b.get("type") == "text"]
                return "\n".join(p for p in parts if p)
        return ""

    # ---- turn parsing (shared by both modes) ----

    class _Turn:
        """Accumulates one assistant turn's worth of CLI events."""

        def __init__(self) -> None:
            self.totals = {"input": 0, "output": 0, "cache_read": 0, "cache_create": 0}
            self.stop_reason = "end_turn"
            self.tool_ids: dict[int, str] = {}
            self.tool_json: dict[int, str] = {}
            self.names_by_id: dict[str, str] = {}
            self.saw_text = False
            self.done = False
            self.error_text: str | None = None

    def _handle(self, payload: dict[str, Any], turn: "ClaudeCLIProvider._Turn") -> list[StreamEvent]:
        """Translate one CLI payload into normalized events."""
        out: list[StreamEvent] = []
        ptype = payload.get("type")

        if ptype == "system" and payload.get("subtype") == "init":
            if sid := payload.get("session_id"):
                self._session_id = sid
                if sid != self._persisted_session:
                    self._save_session(sid)
                    self._persisted_session = sid
            return out

        if ptype == "stream_event":
            ev = payload.get("event") or {}
            etype = ev.get("type")

            if etype == "content_block_start":
                idx = ev.get("index", 0)
                block = ev.get("content_block") or {}
                if block.get("type") == "tool_use":
                    turn.tool_ids[idx] = block.get("id", "")
                    turn.tool_json[idx] = ""
                    turn.names_by_id[turn.tool_ids[idx]] = block.get("name", "")
                    out.append(ToolUseStart(id=turn.tool_ids[idx], name=block.get("name", "")))

            elif etype == "content_block_delta":
                idx = ev.get("index", 0)
                delta = ev.get("delta") or {}
                dtype = delta.get("type")
                # thinking_delta is dropped on purpose: Jarvis speaks answers,
                # not reasoning.
                if dtype == "text_delta":
                    turn.saw_text = True
                    out.append(TextDelta(text=delta.get("text", "")))
                elif dtype == "input_json_delta":
                    turn.tool_json[idx] = turn.tool_json.get(idx, "") + delta.get("partial_json", "")

            elif etype == "content_block_stop":
                idx = ev.get("index", 0)
                if idx in turn.tool_ids:
                    try:
                        parsed = json.loads(turn.tool_json.get(idx) or "{}")
                    except json.JSONDecodeError:
                        parsed = {}
                    out.append(ToolUseEnd(id=turn.tool_ids[idx], input=parsed))

            elif etype == "message_delta":
                if reason := (ev.get("delta") or {}).get("stop_reason"):
                    turn.stop_reason = reason
                if u := ev.get("usage"):
                    turn.totals["output"] += u.get("output_tokens", 0) or 0

            elif etype == "message_start":
                u = ((ev.get("message") or {}).get("usage")) or {}
                turn.totals["input"] += u.get("input_tokens", 0) or 0
                turn.totals["cache_read"] += u.get("cache_read_input_tokens", 0) or 0
                turn.totals["cache_create"] += u.get("cache_creation_input_tokens", 0) or 0
            return out

        if ptype == "user":
            # The CLI reports what each tool returned as a user-role message.
            # This is the only place tool output is visible on this backend, so
            # it is where traceability has to come from.
            content = (payload.get("message") or {}).get("content")
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict) or block.get("type") != "tool_result":
                        continue
                    tool_id = block.get("tool_use_id", "")
                    inner = block.get("content")
                    text = ""
                    if isinstance(inner, list):
                        text = "\n".join(
                            b.get("text", "")
                            for b in inner
                            if isinstance(b, dict) and b.get("type") == "text"
                        )
                    elif isinstance(inner, str):
                        text = inner
                    if not text:
                        continue  # a reference block, not real output
                    out.append(
                        ToolUseResult(
                            id=tool_id,
                            name=turn.names_by_id.get(tool_id, ""),
                            content=text,
                            is_error=bool(block.get("is_error")),
                        )
                    )
            return out

        if ptype == "result":
            turn.done = True
            if payload.get("is_error"):
                turn.stop_reason = "error"
                turn.error_text = str(payload.get("result") or "")[:300]
            elif not turn.saw_text and (text := payload.get("result")):
                # Non-streaming fallback so callers relying on deltas still get
                # the answer.
                out.append(TextDelta(text=text))
                turn.saw_text = True
            if u := payload.get("usage"):
                for key, field in (
                    ("input", "input_tokens"),
                    ("output", "output_tokens"),
                    ("cache_read", "cache_read_input_tokens"),
                    ("cache_create", "cache_creation_input_tokens"),
                ):
                    turn.totals[key] = u.get(field, turn.totals[key]) or turn.totals[key]
        return out

    # ---- persistent process ----

    def _alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def _ensure_process(self, system: str) -> None:
        """Spawn the long-lived CLI, replacing it if the system prompt changed."""
        if self._alive() and self._proc_system == system:
            return
        await self.aclose()

        argv = self._build_argv("", system, persistent=True)
        env = dict(os.environ)
        env.pop("ANTHROPIC_API_KEY", None)  # force subscription auth

        self._proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self._cwd,
            env=env,
            limit=_STREAM_LIMIT,
        )
        self._proc_system = system

        # Drain stderr continuously: enough output there fills the pipe buffer
        # and deadlocks a process we are only reading stdout from.
        async def _drain() -> None:
            assert self._proc is not None and self._proc.stderr is not None
            try:
                async for line in self._proc.stderr:
                    text = line.decode("utf-8", "replace").strip()
                    if text:
                        log.debug("claude_cli.stderr", line=text[:300])
            except Exception:  # noqa: BLE001
                pass

        self._stderr_task = asyncio.create_task(_drain())
        log.info("claude_cli.process_started", pid=self._proc.pid)

    async def aclose(self) -> None:
        if self._stderr_task:
            self._stderr_task.cancel()
            self._stderr_task = None
        proc = self._proc
        self._proc = None
        self._proc_system = None
        if proc and proc.returncode is None:
            try:
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.close()
            except Exception:  # noqa: BLE001
                pass
            proc.kill()
            try:
                await proc.wait()
            except Exception:  # noqa: BLE001
                pass

    async def stream(self, ctx: StreamContext) -> AsyncIterator[StreamEvent]:
        prompt = self._latest_user_text(ctx)
        system = "\n\n".join(sb.text for sb in ctx.system) or "You are Jarvis."

        if not self._persistent:
            async for ev in self._stream_oneshot(prompt, system):
                yield ev
            return

        # One turn at a time: a single process with one stdin/stdout pair cannot
        # interleave conversations.
        async with self._turn_lock:
            try:
                async for ev in self._stream_persistent(prompt, system):
                    yield ev
                return
            except (BrokenPipeError, ConnectionResetError, RuntimeError) as exc:
                log.warning("claude_cli.process_lost", error=str(exc)[:200])
                await self.aclose()

            # The process died mid-conversation; retry once on a fresh one.
            try:
                async for ev in self._stream_persistent(prompt, system):
                    yield ev
            except Exception as exc:  # noqa: BLE001
                log.error("claude_cli.retry_failed", error=str(exc)[:300])
                yield TextDelta(text="I lost my connection to the model. Try that again.")
                yield Usage()
                yield Stop(reason="error")

    async def _stream_persistent(self, prompt: str, system: str) -> AsyncIterator[StreamEvent]:
        await self._ensure_process(system)
        proc = self._proc
        if proc is None or proc.stdin is None or proc.stdout is None:
            raise RuntimeError("CLI process unavailable")

        message = {
            "type": "user",
            "message": {"role": "user", "content": [{"type": "text", "text": prompt}]},
        }
        proc.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        await proc.stdin.drain()

        turn = self._Turn()
        debug_raw = os.environ.get("JARVIS_DEBUG_CLI") == "1"

        while not turn.done:
            try:
                raw = await asyncio.wait_for(proc.stdout.readline(), timeout=self._timeout)
            except asyncio.TimeoutError:
                await self.aclose()
                yield Stop(reason="error")
                return
            except ValueError:
                # One event exceeded StreamReader's 64KB line cap.
                log.warning("claude_cli.line_too_long")
                break
            if not raw:
                raise RuntimeError("CLI closed its output stream")

            line = raw.decode("utf-8", errors="replace").strip()
            if debug_raw:
                log.info("claude_cli.raw", line=line[:400])
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue

            for ev in self._handle(payload, turn):
                yield ev

        if turn.error_text:
            log.error("claude_cli.turn_error", detail=turn.error_text)
            if not turn.saw_text:
                yield TextDelta(text=f"Model error: {turn.error_text}")

        yield Usage(
            input_tokens=turn.totals["input"],
            output_tokens=turn.totals["output"],
            cache_read_tokens=turn.totals["cache_read"],
            cache_creation_tokens=turn.totals["cache_create"],
        )
        yield Stop(reason=turn.stop_reason)

    async def _stream_oneshot(self, prompt: str, system: str) -> AsyncIterator[StreamEvent]:
        """One process per turn. Slower, but useful for debugging in isolation."""
        argv = self._build_argv(prompt, system)
        env = dict(os.environ)
        env.pop("ANTHROPIC_API_KEY", None)

        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self._cwd,
                env=env,
                limit=_STREAM_LIMIT,
            )
        except Exception as exc:  # noqa: BLE001
            log.error("claude_cli.spawn_failed", error=str(exc))
            yield TextDelta(text=f"Could not start the Claude CLI: {exc}")
            yield Usage()
            yield Stop(reason="error")
            return

        stderr_chunks: list[bytes] = []

        async def _drain() -> None:
            assert proc.stderr is not None
            async for chunk in proc.stderr:
                stderr_chunks.append(chunk)

        stderr_task = asyncio.create_task(_drain())
        turn = self._Turn()
        assert proc.stdout is not None
        try:
            while True:
                try:
                    raw = await asyncio.wait_for(proc.stdout.readline(), timeout=self._timeout)
                except (asyncio.TimeoutError, ValueError):
                    break
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                for ev in self._handle(payload, turn):
                    yield ev
            await proc.wait()
            await stderr_task
        finally:
            if proc.returncode is None:
                proc.kill()
            stderr_task.cancel()

        if turn.stop_reason == "error" or (not turn.saw_text and turn.totals["output"] == 0):
            detail = b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()
            log.error("claude_cli.failed", returncode=proc.returncode, stderr=detail[-1500:] or "(empty)")
            if detail and not turn.saw_text:
                yield TextDelta(text=f"Claude CLI error: {detail.splitlines()[-1][:300]}")

        yield Usage(
            input_tokens=turn.totals["input"],
            output_tokens=turn.totals["output"],
            cache_read_tokens=turn.totals["cache_read"],
            cache_creation_tokens=turn.totals["cache_create"],
        )
        yield Stop(reason=turn.stop_reason)



def write_mcp_config(servers: list[Any], out_path: str | Path, *, root: str | Path | None = None) -> Path:
    """Render Jarvis's MCP server list into the CLI's --mcp-config format.

    Relative commands (e.g. `.venv/Scripts/python.exe`) are resolved to absolute
    paths, because the CLI spawns these servers from its own working directory.
    """
    base = Path(root or Path.cwd()).resolve()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    entries: dict[str, dict[str, Any]] = {}
    for s in servers:
        command = s.command
        candidate = base / command
        if candidate.exists():
            command = str(candidate)
        entry: dict[str, Any] = {"command": command, "args": list(s.args)}
        # Only the credentials need naming here — the CLI passes its own
        # environment through to the servers it spawns.
        env = dict(s.env or {})
        for key in ("HA_URL", "HA_TOKEN", "GOOGLE_CREDENTIALS", "GOOGLE_TOKEN"):
            if value := os.environ.get(key):
                env[key] = value
        if env:
            entry["env"] = env
        entries[s.name] = entry

    out.write_text(json.dumps({"mcpServers": entries}, indent=2), encoding="utf-8")
    return out
