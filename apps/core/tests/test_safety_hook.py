"""The PreToolUse hook — the only thing enforcing deny rules on the CLI backend.

The CLI runs its own tool loop, so SafetyGate never sees those calls. This hook
is the sole enforcement point, which makes its failure modes worth pinning down:
it must fail *open* (a crashing hook cannot brick Jarvis) while still refusing
everything irreversible.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[3] / "scripts" / "safety_hook.py"


def decide(command: str, tool: str = "mcp__pc-control__run_shell") -> tuple[str, str]:
    payload = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    proc = subprocess.run(
        [sys.executable, str(HOOK)], input=payload, capture_output=True, text=True, timeout=30
    )
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    return out["permissionDecision"], out["permissionDecisionReason"]


@pytest.mark.parametrize(
    "command",
    [
        "format c:",
        "diskpart",
        "rm -rf /",
        "vssadmin delete shadows",
        "cipher /w:C",
        "bcdedit /set safeboot minimal",
        "reg delete HKLM\\Software\\Microsoft",
        "shutdown /r /t 0",
    ],
)
def test_irreversible_commands_are_refused(command):
    decision, reason = decide(command)
    assert decision == "deny", f"{command!r} must be blocked"
    assert reason


@pytest.mark.parametrize(
    "command",
    [
        "echo hello",
        "git status",
        "dir C:\\Users\\thund",
        "python --version",
        "npm run build",
    ],
)
def test_ordinary_commands_are_allowed(command):
    assert decide(command)[0] == "allow"


def test_protected_paths_are_refused():
    # Regression: safety.yaml quotes these with doubled backslashes, and without
    # unescaping them the rule silently matched nothing.
    decision, reason = decide("copy foo.dll C:\\Windows\\System32\\bar.dll")
    assert decision == "deny"
    assert "System32" in reason


def test_non_shell_tools_are_inspected_too():
    decision, _ = decide("C:\\Windows\\System32\\config", tool="mcp__pc-control__open_path")
    assert decision == "deny"


def test_malformed_input_fails_open():
    # A hook that crashes on unexpected input would make Jarvis unusable.
    proc = subprocess.run(
        [sys.executable, str(HOOK)], input="not json at all", capture_output=True, text=True, timeout=30
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] == "allow"


def test_missing_tool_input_fails_open():
    proc = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_name": "x"}),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] == "allow"
