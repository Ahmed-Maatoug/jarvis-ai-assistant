"""Conversation loop.

Given a user turn (text), drives the LLM → tool → LLM cycle until the model
emits `end_turn`. Handles: streaming, tool dispatch via MCP, safety gating,
budget metering, audit logging, confirmation callbacks.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from jarvis_shared import (
    AuditEntry,
    ConfirmationRequest,
    Message,
    Role,
    Stop,
    SystemBlock,
    TextDelta,
    ToolCall,
    ToolResult,
    ToolUseEnd,
    ToolUseResult,
    ToolUseStart,
    Usage,
)

from . import fastpath
from . import logging as jlog
from .llm.base import CacheHints, StreamContext
from .llm.router import LLMRouter
from .mcp.registry import MCPRegistry
from .safety.audit import AuditLog
from .safety.budget import BudgetTracker
from .safety.gate import GateDecision, SafetyGate
from .session.memory import ConversationMemory
from .settings import SafetyConfig, SessionConfig

log = jlog.get(__name__)

# Callback signature for asking the user to confirm a tool call.
# Returns "approve", "deny", "approve_session", or "approve_task".
ConfirmCallback = Callable[[ConfirmationRequest], Awaitable[str]]

# Callback for streaming text to the caller (voice/PWA/CLI).
TextCallback = Callable[[str], Awaitable[None]]

# Callback for activity worth showing the user: tool starts, results, blocks.
# Lets the console show what Jarvis is *doing*, not just what it says.
ActivityCallback = Callable[[dict], Awaitable[None]]


@dataclass
class OrchestratorResult:
    text: str
    stop_reason: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    turn_id: str


@dataclass
class Orchestrator:
    router: LLMRouter
    registry: MCPRegistry
    memory: ConversationMemory
    audit: AuditLog
    budget: BudgetTracker
    gate: SafetyGate
    session_cfg: SessionConfig
    safety_cfg: SafetyConfig
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    memory_db: str = "data/memory.db"
    tasks_db: str = "data/tasks.db"
    fastpath_enabled: bool = True

    async def _run_fastpath(
        self,
        hit: fastpath.FastPathResult,
        turn_id: str,
        on_text: TextCallback | None,
        on_activity: ActivityCallback | None,
    ) -> OrchestratorResult:
        """Serve a locally-matched command without touching the model."""
        started = time.perf_counter()

        async def run_tool(name: str, args: dict) -> tuple[str, bool]:
            found = self.registry.find(name)
            if not found:
                return f"tool {name!r} unavailable", True
            client, _ref = found
            return await client.call(name, args)

        if on_activity and hit.tool:
            await on_activity({"kind": "fastpath", "tool": hit.intent})

        speech = await fastpath.execute(hit, run_tool)
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        if on_text:
            await on_text(speech)

        self.memory.append(Message(role=Role.assistant, content=speech))
        self.audit.write(
            AuditEntry(
                session_id=self.session_id,
                turn_id=turn_id,
                kind="tool_call",
                payload={
                    "via": "fastpath",
                    "intent": hit.intent,
                    "tool": hit.tool,
                    "args": hit.args,
                    "elapsed_ms": elapsed_ms,
                },
            )
        )
        log.info("fastpath.served", intent=hit.intent, ms=elapsed_ms)

        return OrchestratorResult(
            text=speech,
            stop_reason="end_turn",
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            turn_id=turn_id,
        )

    async def handle(
        self,
        user_text: str,
        *,
        on_text: TextCallback | None = None,
        on_confirm: ConfirmCallback | None = None,
        on_activity: ActivityCallback | None = None,
        locale: str = "en",
    ) -> OrchestratorResult:
        self.budget.reset_task()
        turn_id = uuid.uuid4().hex

        self.memory.append(Message(role=Role.user, content=user_text))
        self.audit.write(
            AuditEntry(session_id=self.session_id, turn_id=turn_id, kind="user_msg", payload={"text": user_text})
        )

        # Common commands resolve locally in well under a second. Only fall
        # through to the model when the request is genuinely ambiguous.
        if self.fastpath_enabled and (hit := fastpath.match(user_text, locale)):
            return await self._run_fastpath(hit, turn_id, on_text, on_activity)

        system = self._build_system_blocks(locale)
        tools = self.registry.all_tools()
        collected_text: list[str] = []
        stop_reason = "end_turn"
        total_in = total_out = 0
        total_cost = 0.0

        for iteration in range(self.safety_cfg.loops.max_iterations_per_task):
            routed = self.router.route("general")
            ctx = StreamContext(
                messages=self.memory.as_list(),
                system=system,
                tools=tools if tools else None,
                max_tokens=4096,
                cache=CacheHints(cache_system=True, cache_tools=True),
                model_override=routed.model,
            )

            tool_calls: list[ToolCall] = []
            iter_text: list[str] = []
            iter_usage: Usage | None = None
            names_by_id: dict[str, str] = {}

            async for event in routed.provider.stream(ctx):
                if isinstance(event, TextDelta):
                    iter_text.append(event.text)
                    if on_text:
                        await on_text(event.text)
                elif isinstance(event, ToolUseStart):
                    names_by_id[event.id] = event.name
                    if on_activity:
                        await on_activity(
                            {"kind": "tool_start", "tool": event.name, "id": event.id}
                        )
                elif isinstance(event, ToolUseEnd):
                    tool_calls.append(
                        ToolCall(id=event.id, name=names_by_id.get(event.id, ""), input=event.input)
                    )
                    if on_activity:
                        # Arguments arrive only once the input JSON is complete,
                        # so this is the first point the call can be logged with
                        # any useful detail.
                        await on_activity(
                            {
                                "kind": "tool_args",
                                "tool": names_by_id.get(event.id, ""),
                                "id": event.id,
                                "args": event.input,
                                "purpose": user_text[:200],
                            }
                        )
                elif isinstance(event, ToolUseResult):
                    if on_activity:
                        await on_activity(
                            {
                                "kind": "tool_result",
                                "tool": event.name or names_by_id.get(event.id, ""),
                                "id": event.id,
                                "content": event.content,
                                "is_error": event.is_error,
                            }
                        )
                elif isinstance(event, Usage):
                    iter_usage = event
                elif isinstance(event, Stop):
                    stop_reason = event.reason

            assistant_text = "".join(iter_text)
            collected_text.append(assistant_text)

            # Record usage + cost
            if iter_usage:
                total_in += iter_usage.input_tokens
                total_out += iter_usage.output_tokens
                cost = routed.provider.estimate_cost_usd(
                    iter_usage.input_tokens, iter_usage.output_tokens, iter_usage.cache_read_tokens
                )
                total_cost += cost
                self.budget.add(cost)
                self.audit.write(
                    AuditEntry(
                        session_id=self.session_id,
                        turn_id=turn_id,
                        kind="llm_call",
                        payload={
                            "model": routed.model,
                            "input_tokens": iter_usage.input_tokens,
                            "output_tokens": iter_usage.output_tokens,
                            "cache_read": iter_usage.cache_read_tokens,
                        },
                        cost_usd=cost,
                    )
                )

            # Assistant message → memory
            self.memory.append(
                Message(role=Role.assistant, content=assistant_text, tool_calls=tool_calls)
            )
            self.audit.write(
                AuditEntry(
                    session_id=self.session_id,
                    turn_id=turn_id,
                    kind="assistant_msg",
                    payload={"text": assistant_text, "tool_calls": [tc.model_dump() for tc in tool_calls]},
                )
            )

            if stop_reason != "tool_use" or not tool_calls:
                break

            # Dispatch tool calls
            tool_results: list[ToolResult] = []
            for tc in tool_calls:
                result_text, is_error = await self._dispatch_tool(tc, turn_id, on_confirm)
                tool_results.append(ToolResult(tool_use_id=tc.id, content=result_text, is_error=is_error))
            self.memory.append(Message(role=Role.tool, content="", tool_results=tool_results))

        return OrchestratorResult(
            text="".join(collected_text),
            stop_reason=stop_reason,
            input_tokens=total_in,
            output_tokens=total_out,
            cost_usd=total_cost,
            turn_id=turn_id,
        )

    async def _dispatch_tool(
        self, tc: ToolCall, turn_id: str, on_confirm: ConfirmCallback | None
    ) -> tuple[str | list[dict], bool]:
        """Run one tool call. Text comes back as a string; a tool that returns
        an image comes back as content blocks, so the model can see it rather
        than read its base64."""
        tools = {t.name: t for t in self.registry.all_tools()}
        spec = tools.get(tc.name)
        if not spec:
            return f"tool {tc.name!r} not found", True

        gate_res = self.gate.evaluate(spec, tc.input, now=time.time(), session_id=self.session_id)
        if gate_res.decision == GateDecision.block:
            self.audit.write(
                AuditEntry(
                    session_id=self.session_id,
                    turn_id=turn_id,
                    kind="safety_block",
                    payload={"tool": tc.name, "args": tc.input, "reason": gate_res.reason},
                )
            )
            return f"BLOCKED by safety layer: {gate_res.reason}", True

        if gate_res.decision == GateDecision.require_confirmation:
            if not on_confirm:
                return "confirmation required but no confirmation callback is wired", True
            req = ConfirmationRequest(
                id=uuid.uuid4().hex,
                tool=tc.name,
                server=spec.server,
                args=tc.input,
                risk=spec.risk,
                reason=gate_res.reason,
            )
            decision = await on_confirm(req)
            self.audit.write(
                AuditEntry(
                    session_id=self.session_id,
                    turn_id=turn_id,
                    kind="confirmation",
                    payload={"tool": tc.name, "args": tc.input, "decision": decision, "reason": gate_res.reason},
                )
            )
            if decision == "deny":
                return "user denied", True
            if decision in ("approve_session", "approve_task"):
                self.gate.grant_session_approval(
                    self.session_id,
                    spec.server,
                    tc.name,
                    self.safety_cfg.confirmations.default_session_scope_seconds,
                    scope="session" if decision == "approve_session" else "task",
                )

        # Actually call
        found = self.registry.find(tc.name)
        if not found:
            return f"tool {tc.name!r} vanished from registry", True
        client, _ref = found
        try:
            result_text, is_error = await client.call(tc.name, tc.input)
        except Exception as exc:  # noqa: BLE001
            self.audit.write(
                AuditEntry(
                    session_id=self.session_id,
                    turn_id=turn_id,
                    kind="error",
                    payload={"tool": tc.name, "error": str(exc)},
                )
            )
            return f"tool error: {exc}", True

        self.audit.write(
            AuditEntry(
                session_id=self.session_id,
                turn_id=turn_id,
                kind="tool_call",
                payload={"tool": tc.name, "args": tc.input, "is_error": is_error,
                         "result_preview": _preview(result_text)},
            )
        )
        return result_text, is_error

def _preview(result: object) -> str:
    """A short, readable trace of a tool result for the audit log.

    Slicing the raw value would put half a megabyte of base64 into the audit
    database every time somebody takes a screenshot, and the log exists to be
    read by a person.
    """
    if isinstance(result, str):
        return result[:500]
    if isinstance(result, list):
        parts = []
        for block in result:
            kind = block.get("type") if isinstance(block, dict) else "?"
            if kind == "text":
                parts.append(str(block.get("text", ""))[:200])
            elif kind == "image":
                source = block.get("source", {}) if isinstance(block, dict) else {}
                size = len(str(source.get("data", "")))
                parts.append(f"<image {source.get('media_type', '?')}, {size} b64 chars>")
            else:
                parts.append(f"<{kind}>")
        return " ".join(parts)[:500]
    return str(result)[:500]


    def _build_system_blocks(self, locale: str) -> list[SystemBlock]:
        # Rebuilt per turn so a fact stored mid-conversation (like your name)
        # is known on the very next reply rather than after a restart.
        from .persona import build_system_blocks

        return build_system_blocks(
            self.session_cfg.system_prompt, locale=locale, memory_db=self.memory_db
        )
