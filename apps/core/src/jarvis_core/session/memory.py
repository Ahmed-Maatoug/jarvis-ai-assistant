"""Conversation memory: rolling window + placeholder for summarization + vector recall.

Phase 1: rolling window only. Phase 3 wires in mcp-memory for vector recall.
Phase 3: background summarizer of older turns.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from jarvis_shared import Message


@dataclass
class ConversationMemory:
    window: int = 12
    messages: deque[Message] = field(default_factory=deque)

    def append(self, msg: Message) -> None:
        self.messages.append(msg)
        # Rolling window trim
        while len(self.messages) > self.window * 2:  # keep pairs
            self.messages.popleft()

    def as_list(self) -> list[Message]:
        return list(self.messages)

    def clear(self) -> None:
        self.messages.clear()
