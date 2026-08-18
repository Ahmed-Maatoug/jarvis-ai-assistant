"""Builds the system prompt, with everything Jarvis already knows folded in.

Known facts are injected as a cached prefix block rather than left for the model
to fetch with `recall`. Two reasons: it removes a tool round-trip from every
single turn, and it means Jarvis greets you by name immediately instead of
looking you up first.
"""

from __future__ import annotations

from pathlib import Path

from jarvis_shared import SystemBlock

from . import logging as jlog

log = jlog.get(__name__)


def load_known_facts(db_path: str | Path = "data/memory.db") -> dict[str, str]:
    """Read stored facts. Never raises — memory is an enhancement, not a dependency."""
    try:
        from mcp_memory.store import MemoryStore

        return MemoryStore(db_path).recall()
    except Exception as exc:  # noqa: BLE001
        log.warning("persona.memory_unavailable", error=str(exc))
        return {}


def build_system_blocks(
    base_prompt: str,
    *,
    locale: str = "en",
    memory_db: str | Path = "data/memory.db",
) -> list[SystemBlock]:
    facts = load_known_facts(memory_db)

    if facts:
        lines = "\n".join(f"- {k}: {v}" for k, v in sorted(facts.items()))
        known = (
            "\n\n## What you already know about the user\n"
            f"{lines}\n"
            "Treat these as established. Do not ask for any of them again."
        )
    else:
        known = (
            "\n\n## What you already know about the user\n"
            "Nothing yet — you have not met. Greet them, ask their name, and store it "
            'with remember(key="user_name", ...) before moving on.'
        )

    locale_hint = f"\n\nActive interface language: {locale}. Reply in the user's language."

    # One block, cached: it only changes when memory changes, so the prefix stays
    # stable across turns and the cache keeps hitting.
    return [SystemBlock(text=base_prompt + known + locale_hint, cache=True)]


def user_name(memory_db: str | Path = "data/memory.db") -> str | None:
    return load_known_facts(memory_db).get("user_name")
