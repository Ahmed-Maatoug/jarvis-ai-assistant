"""Regression tests for CLI binary resolution.

On Windows `claude` on PATH is a .CMD batch shim. cmd.exe mangles arguments
containing newlines, and Jarvis's system prompt is a multi-line YAML block, so
routing through the shim silently dropped every flag after --system-prompt and
the CLI fell back to plain-text output. The failure mode was an empty reply with
returncode 0 and no stderr, which is why this is worth pinning down.
"""

from pathlib import Path

import pytest

from jarvis_core.llm import claude_cli_provider as mod


@pytest.fixture
def npm_layout(tmp_path, monkeypatch):
    """Recreate the npm global-install layout: a .CMD shim beside the real exe."""
    shim = tmp_path / "claude.CMD"
    shim.write_text("@echo off\n")
    native = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    native.parent.mkdir(parents=True)
    native.write_bytes(b"MZ")
    monkeypatch.setattr(mod.shutil, "which", lambda _n: str(shim))
    return shim, native


def test_prefers_native_exe_over_cmd_shim(npm_layout):
    _shim, native = npm_layout
    assert mod.resolve_cli() == str(native)


def test_explicit_path_wins(npm_layout, tmp_path):
    custom = tmp_path / "elsewhere.exe"
    assert mod.resolve_cli(str(custom)) == str(custom)


def test_falls_back_to_shim_when_native_missing(tmp_path, monkeypatch):
    shim = tmp_path / "claude.CMD"
    shim.write_text("@echo off\n")
    monkeypatch.setattr(mod.shutil, "which", lambda _n: str(shim))
    assert mod.resolve_cli() == str(shim)


def test_non_shim_path_used_directly(tmp_path, monkeypatch):
    posix_style = tmp_path / "claude"
    posix_style.write_text("#!/bin/sh\n")
    monkeypatch.setattr(mod.shutil, "which", lambda _n: str(posix_style))
    assert mod.resolve_cli() == str(posix_style)


def test_raises_when_absent(monkeypatch):
    monkeypatch.setattr(mod.shutil, "which", lambda _n: None)
    with pytest.raises(mod.ClaudeCLINotFound):
        mod.resolve_cli()


def test_multiline_system_prompt_survives_argv(npm_layout):
    """The prompt must reach argv intact — this is what the shim was breaking."""
    provider = mod.ClaudeCLIProvider(model="sonnet")
    multi = "You are Jarvis.\n\nBe concise.\nMatch the user's language."
    argv = provider._build_argv("hi", multi)
    assert argv[argv.index("--system-prompt") + 1] == multi
    # Flags after the multi-line value must still be present.
    assert "--output-format" in argv
    assert argv[argv.index("--output-format") + 1] == "stream-json"
