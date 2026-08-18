"""Argv construction and stream parsing for the subscription-backed provider.

These are the two places a mistake would be silent: a missing flag makes the
CLI prompt for permission and hang, and a mis-parsed event makes Jarvis go mute.
"""

import json

import pytest

from jarvis_core.llm.claude_cli_provider import ClaudeCLIProvider, write_mcp_config
from jarvis_core.settings import MCPServerConfig


@pytest.fixture
def provider(tmp_path):
    cfg = write_mcp_config(
        [MCPServerConfig(name="pc-control", command="python", args=["-m", "x"])],
        tmp_path / "mcp.json",
        root=tmp_path,
    )
    return ClaudeCLIProvider(
        model="sonnet",
        cli_path="claude",
        mcp_config_path=cfg,
        mcp_server_names=["pc-control"],
    )


def test_argv_strips_builtin_tools(provider):
    argv = provider._build_argv("hi", "You are Jarvis.")
    assert "--disallowedTools" in argv
    assert "Bash" in argv and "Read" in argv


def test_argv_allowlists_jarvis_mcp_servers(provider):
    # Without this the CLI has no one to ask for permission and denies the call.
    argv = provider._build_argv("hi", "sys")
    assert "--allowedTools" in argv
    assert "mcp__pc-control" in argv


def test_argv_uses_custom_system_prompt(provider):
    argv = provider._build_argv("hi", "You are Jarvis.")
    assert argv[argv.index("--system-prompt") + 1] == "You are Jarvis."


def test_argv_resumes_after_first_turn(provider):
    first = provider._build_argv("one", "sys")
    assert "--session-id" in first
    second = provider._build_argv("two", "sys")
    assert "--resume" in second
    assert second[second.index("--resume") + 1] == first[first.index("--session-id") + 1]


def test_write_mcp_config_resolves_relative_command(tmp_path):
    exe = tmp_path / "venv" / "python.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    out = write_mcp_config(
        [MCPServerConfig(name="s", command="venv/python.exe", args=["-m", "s"])],
        tmp_path / "mcp.json",
        root=tmp_path,
    )
    entry = json.loads(out.read_text())["mcpServers"]["s"]
    assert entry["command"] == str(exe)


def test_subscription_usage_is_not_budget_metered(provider):
    # Subscription turns must not consume the API dollar budget.
    assert provider.estimate_cost_usd(10_000, 5_000, 0) == 0.0
