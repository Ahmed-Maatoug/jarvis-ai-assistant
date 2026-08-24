"""Locating the Claude CLI binary.

This lives in the shared package rather than in core because two things need
it now — core's LLM provider and the coder tool server — and the rule is one
concept, one place. A tool server must stay independently runnable, so it
cannot reach into `apps/core`; putting the resolver here lets both import the
same answer without either depending on the other.

Uses stdlib logging deliberately: shared code must not pull in core's
structured-logging setup, or it stops being shareable.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

log = logging.getLogger(__name__)

_SHIM_SUFFIXES = {".cmd", ".bat", ".ps1"}


class ClaudeCLINotFound(RuntimeError):
    """Raised when no `claude` executable can be located."""


def resolve_cli(explicit: str | None = None) -> str:
    """Find the real Claude binary, preferring it over any shell shim.

    On Windows `claude` on PATH is `claude.CMD`, a batch wrapper. Batch files
    are parsed by cmd.exe, which mangles arguments containing newlines — a
    multi-line system prompt caused every flag after it to be silently dropped
    and the CLI fell back to plain-text output. Invoking the native executable
    goes straight through CreateProcess and passes arguments through verbatim.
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
        if shim.suffix.lower() not in _SHIM_SUFFIXES:
            return str(shim)
        log.warning("claude CLI resolved to a shell shim only: %s", shim)
        return str(shim)

    raise ClaudeCLINotFound(
        "`claude` CLI not found on PATH. Install with: npm install -g @anthropic-ai/claude-code"
    )
