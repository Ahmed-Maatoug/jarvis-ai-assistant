"""Re-export of the shared authority rules.

The decision about whose word counts lives in core, beside the safety gate, so
that speaking it and typing it get the same answer. This module only exists so
the Discord bot's imports keep reading naturally.
"""

from jarvis_core.safety.authority import (
    NO,
    PRIVATE,
    YES,
    ACTING,
    Request,
    Verdict,
    approval_prompt,
    judge,
    read_answer,
)

__all__ = [
    "ACTING", "NO", "PRIVATE", "YES",
    "Request", "Verdict", "approval_prompt", "judge", "read_answer",
]
