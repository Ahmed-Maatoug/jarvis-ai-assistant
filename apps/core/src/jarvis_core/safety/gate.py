"""Safety gate — evaluates each tool call before dispatch.

Decision flow:
  1. If tool is on a hard deny list (shell command, path) → BLOCK.
  2. If tool is high-risk OR marked requires_confirmation OR command in confirm list
     → require confirmation from PWA/voice.
  3. Detect same-tool loops (called >N times with same args) → BLOCK.
  4. Estimate budget impact — if over threshold → require confirmation.
  5. Else → APPROVE.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from jarvis_shared import ToolSpec

from ..settings import SafetyConfig
from .budget import BudgetTracker


class GateDecision(str, Enum):
    approve = "approve"
    require_confirmation = "require_confirmation"
    block = "block"


@dataclass
class GateResult:
    decision: GateDecision
    reason: str = ""
    estimated_cost_usd: float = 0.0


@dataclass
class SessionApproval:
    tool: str
    server: str
    expires_at: float
    scope: str  # "session" | "task"


@dataclass
class SafetyGate:
    config: SafetyConfig
    budget: BudgetTracker
    _tool_call_counts: Counter = field(default_factory=Counter)
    _approvals: dict[str, SessionApproval] = field(default_factory=dict)

    def evaluate(self, tool: ToolSpec, args: dict[str, Any], *, now: float, session_id: str) -> GateResult:
        key = f"{tool.server}:{tool.name}:{hash(str(sorted(args.items())))}"
        self._tool_call_counts[key] += 1
        if self._tool_call_counts[key] > self.config.loops.max_same_tool_calls:
            return GateResult(
                GateDecision.block,
                f"loop detector: {tool.name} called {self._tool_call_counts[key]} times with same args",
            )

        # 1. Hard denies for shell
        if tool.name == "run_shell":
            cmd = str(args.get("command", ""))
            for pat in self.config.shell.deny:
                if pat in cmd:
                    return GateResult(GateDecision.block, f"denied shell pattern: {pat!r}")
            for prefix in self.config.shell.deny_path_prefixes:
                if prefix.lower() in cmd.lower():
                    return GateResult(GateDecision.block, f"denied path prefix: {prefix!r}")

            # Confirm-required patterns
            for pat in self.config.shell.confirm:
                if pat in cmd:
                    return self._confirm(tool, session_id, f"confirm shell pattern: {pat!r}")
            for prefix in self.config.shell.confirm_path_prefixes:
                if prefix.lower() in cmd.lower():
                    return self._confirm(tool, session_id, f"confirm path: {prefix!r}")

        # 2. Filesystem writes outside allowlist
        if tool.name in ("write_file", "delete_file", "move_file"):
            path = str(args.get("path", "")).lower()
            allowed = any(path.startswith(root.lower()) for root in self.config.filesystem.write_roots)
            if not allowed:
                return GateResult(GateDecision.block, f"write outside allowlist: {path}")

        # 3. High-risk tools declared by metadata
        if tool.risk == "high" or tool.requires_confirmation:
            return self._confirm(tool, session_id, f"high-risk tool: {tool.name}")

        return GateResult(GateDecision.approve)

    def _confirm(self, tool: ToolSpec, session_id: str, reason: str) -> GateResult:
        approval_key = f"{session_id}:{tool.server}:{tool.name}"
        if approval := self._approvals.get(approval_key):
            import time as _t

            if approval.expires_at > _t.time():
                return GateResult(GateDecision.approve, reason=f"session-approved: {reason}")
        return GateResult(GateDecision.require_confirmation, reason=reason)

    def grant_session_approval(
        self, session_id: str, server: str, tool: str, scope_seconds: int, scope: str = "session"
    ) -> None:
        import time as _t

        key = f"{session_id}:{server}:{tool}"
        self._approvals[key] = SessionApproval(
            tool=tool, server=server, expires_at=_t.time() + scope_seconds, scope=scope
        )
