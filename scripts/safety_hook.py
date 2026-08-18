#!/usr/bin/env python
"""PreToolUse hook — puts SafetyGate back in the loop on the CLI backend.

The Claude CLI runs its own tool loop, so Jarvis's orchestrator never sees those
calls and its deny lists never applied. The CLI does call this hook before every
tool, which is the seam where the rules can be enforced.

Deliberately dependency-free and self-contained: it reads `config/safety.yaml`
directly rather than importing jarvis_core, so it starts in milliseconds and
cannot be broken by an unrelated change to the app. It is on the critical path
of every single tool call.

Contract: read one JSON object on stdin, print one JSON object on stdout.
Anything unexpected fails open with a logged warning — a crashing hook must not
make Jarvis unusable, but it must say so loudly.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAFETY_FILE = ROOT / "config" / "safety.yaml"
AUDIT_LOG = ROOT / "logs" / "safety-hook.jsonl"

# Patterns that are refused outright regardless of config. These are the ones
# where a mistake is unrecoverable, so they are not left to a YAML file someone
# might edit casually.
_ALWAYS_DENY = [
    r"\bformat\s+[a-z]:",
    r"\bdiskpart\b",
    r"\brm\s+-rf\s+[/~]",
    r"\bmkfs\b",
    r"\bdd\s+if=.*of=/dev/",
    r"Remove-Item.*-Recurse.*[Cc]:\\\\?(\s|$|\")",
    r"\bcipher\s+/w",
    r"\bbcdedit\b",
    r"\breg\s+delete\s+HK(LM|EY_LOCAL)",
    r"\bvssadmin\s+delete\b",
    r"\bshutdown\s+/[rs]\b",
]


def _load_rules() -> dict:
    """Parse the shell rules out of safety.yaml without needing a YAML library."""
    rules = {"deny": [], "deny_path_prefixes": [], "confirm": []}
    if not SAFETY_FILE.exists():
        return rules
    section = None
    try:
        for raw in SAFETY_FILE.read_text(encoding="utf-8").splitlines():
            line = raw.rstrip()
            if not line.strip() or line.strip().startswith("#"):
                continue
            stripped = line.strip()
            if stripped.endswith(":") and not stripped.startswith("-"):
                key = stripped[:-1].strip()
                section = key if key in rules else (None if line[:1] != " " else section)
                continue
            if section and stripped.startswith("- "):
                value = stripped[2:].strip()
                quoted = value[:1] in {'"', "'"} and value[-1:] == value[:1]
                value = value.strip('"').strip("'")
                # A double-quoted YAML scalar escapes backslashes, so
                # "C:\\Windows\\System32" denotes C:\Windows\System32. Without
                # undoing that, every Windows path rule silently never matched.
                if quoted:
                    value = value.replace("\\\\", "\\")
                if value:
                    rules[section].append(value)
    except Exception:  # noqa: BLE001
        pass
    return rules


def _audit(decision: str, tool: str, reason: str, command: str) -> None:
    try:
        AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "ts": datetime.now(timezone.utc).isoformat(),
                        "decision": decision,
                        "tool": tool,
                        "reason": reason,
                        "command": command[:400],
                    }
                )
                + "\n"
            )
    except Exception:  # noqa: BLE001
        pass


def _extract_command(tool_input: dict) -> str:
    """Pull whatever text this tool would execute, whatever the field is called."""
    for key in ("command", "path", "file_path", "script", "cmd"):
        value = tool_input.get(key)
        if isinstance(value, str):
            return value
    return json.dumps(tool_input)[:600]


def _deny(reason: str) -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _allow() -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": "within Jarvis safety policy",
        }
    }


def evaluate(tool_name: str, tool_input: dict) -> tuple[bool, str]:
    """Return (allowed, reason)."""
    command = _extract_command(tool_input)
    haystack = command.lower()

    for pattern in _ALWAYS_DENY:
        if re.search(pattern, command, re.IGNORECASE):
            return False, f"blocked: matches an irreversible-operation rule ({pattern})"

    rules = _load_rules()
    for needle in rules["deny"]:
        if needle.lower().strip() and needle.lower().strip() in haystack:
            return False, f"blocked by safety.yaml deny rule: {needle!r}"
    for prefix in rules["deny_path_prefixes"]:
        if prefix.lower().strip() and prefix.lower().strip() in haystack:
            return False, f"blocked: touches a protected location ({prefix})"

    return True, "ok"


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        # Fail open, but make the failure visible rather than silent.
        print(json.dumps(_allow()))
        _audit("allow", "?", "hook received unreadable input", "")
        return 0

    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input") or {}

    try:
        allowed, reason = evaluate(tool_name, tool_input)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps(_allow()))
        _audit("allow", tool_name, f"hook error, failed open: {exc}", "")
        return 0

    _audit("allow" if allowed else "deny", tool_name, reason, _extract_command(tool_input))
    print(json.dumps(_allow() if allowed else _deny(reason)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
