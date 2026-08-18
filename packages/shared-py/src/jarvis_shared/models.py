from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal, Union

from pydantic import BaseModel, Field


class Role(str, Enum):
    user = "user"
    assistant = "assistant"
    system = "system"
    tool = "tool"


class ToolCall(BaseModel):
    id: str
    name: str
    input: dict[str, Any]


class ToolResult(BaseModel):
    tool_use_id: str
    content: str | list[dict[str, Any]]
    is_error: bool = False


class Message(BaseModel):
    role: Role
    content: str | list[dict[str, Any]]
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_results: list[ToolResult] = Field(default_factory=list)
    ts: datetime = Field(default_factory=datetime.utcnow)


class SystemBlock(BaseModel):
    text: str
    cache: bool = False


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]
    risk: Literal["low", "medium", "high"] = "low"
    requires_confirmation: bool = False
    server: str = ""


class ProviderCaps(BaseModel):
    vision: bool = False
    tool_use: Literal["strong", "weak", "none"] = "strong"
    caching: bool = False
    max_ctx: int = 200_000
    streaming: bool = True


# --- Stream events (provider-agnostic) ---


class TextDelta(BaseModel):
    kind: Literal["text_delta"] = "text_delta"
    text: str


class ToolUseStart(BaseModel):
    kind: Literal["tool_use_start"] = "tool_use_start"
    id: str
    name: str


class ToolUseInput(BaseModel):
    kind: Literal["tool_use_input"] = "tool_use_input"
    id: str
    partial_json: str


class ToolUseEnd(BaseModel):
    kind: Literal["tool_use_end"] = "tool_use_end"
    id: str
    input: dict[str, Any]


class ToolUseResult(BaseModel):
    """What a tool actually returned.

    Emitted so tool output can be recorded for traceability even when the
    backend runs its own tool loop — otherwise only the fact that a tool ran is
    visible, never what it produced.
    """

    kind: Literal["tool_use_result"] = "tool_use_result"
    id: str
    name: str = ""
    content: str = ""
    is_error: bool = False


class Usage(BaseModel):
    kind: Literal["usage"] = "usage"
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0


class Stop(BaseModel):
    kind: Literal["stop"] = "stop"
    reason: str  # end_turn, tool_use, max_tokens, stop_sequence, error


StreamEvent = Union[
    TextDelta, ToolUseStart, ToolUseInput, ToolUseEnd, ToolUseResult, Usage, Stop
]


# --- Confirmation ---


class ConfirmationRequest(BaseModel):
    id: str
    tool: str
    server: str
    args: dict[str, Any]
    risk: Literal["low", "medium", "high"]
    reason: str
    estimated_cost_usd: float = 0.0
    ts: datetime = Field(default_factory=datetime.utcnow)


class ConfirmationResponse(BaseModel):
    id: str
    decision: Literal["approve", "deny", "approve_session", "approve_task"]
    scope_seconds: int | None = None


# --- Audit ---


class AuditEntry(BaseModel):
    ts: datetime = Field(default_factory=datetime.utcnow)
    session_id: str
    turn_id: str
    kind: Literal["llm_call", "tool_call", "confirmation", "safety_block", "user_msg", "assistant_msg", "error"]
    payload: dict[str, Any]
    cost_usd: float = 0.0
