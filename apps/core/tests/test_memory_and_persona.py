"""Memory durability and persona assembly.

The point of this feature is that Jarvis knows your name after a restart, so
these tests exercise persistence rather than just the happy in-process path.
"""

import pytest

from jarvis_core.persona import build_system_blocks, user_name
from mcp_memory.store import MemoryStore


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "memory.db")


def test_fact_survives_a_new_store_instance(db):
    MemoryStore(db).remember("user_name", "Skander", "identity")
    # A separate instance stands in for a restarted process.
    assert MemoryStore(db).recall("user_name") == {"user_name": "Skander"}


def test_remember_overwrites_and_reports_change(db):
    store = MemoryStore(db)
    store.remember("timezone", "UTC")
    msg = store.remember("timezone", "Africa/Tunis")
    assert "UTC" in msg and "Africa/Tunis" in msg
    assert store.recall("timezone") == {"timezone": "Africa/Tunis"}


def test_keys_are_case_insensitive(db):
    store = MemoryStore(db)
    store.remember("User_Name", "Skander")
    assert store.recall("user_name") == {"user_name": "Skander"}


def test_search_matches_key_or_value(db):
    store = MemoryStore(db)
    store.remember("favourite_language", "Arabic")
    assert store.search("arab") == {"favourite_language": "Arabic"}
    assert store.search("favourite") == {"favourite_language": "Arabic"}


def test_forget_removes(db):
    store = MemoryStore(db)
    store.remember("temp", "x")
    assert "forgot" in store.forget("temp")
    assert store.recall("temp") == {}
    assert "no such fact" in store.forget("temp")


def test_session_id_round_trips(db):
    store = MemoryStore(db)
    store.save_session("claude_cli", "abc-123")
    assert store.load_session("claude_cli") == "abc-123"
    # Saving again replaces rather than accumulating.
    store.save_session("claude_cli", "def-456")
    assert store.load_session("claude_cli") == "def-456"


def test_persona_asks_for_name_when_memory_is_empty(db):
    blocks = build_system_blocks("BASE", memory_db=db)
    text = blocks[0].text
    assert "you have not met" in text.lower()
    assert "remember(" in text


def test_persona_injects_known_facts_and_forbids_reasking(db):
    MemoryStore(db).remember("user_name", "Skander", "identity")
    text = build_system_blocks("BASE", memory_db=db)[0].text
    assert "user_name: Skander" in text
    assert "Do not ask for any of them again" in text


def test_persona_block_is_cached(db):
    # The prefix must stay cacheable or every turn pays full input cost.
    assert build_system_blocks("BASE", memory_db=db)[0].cache is True


def test_persona_survives_unreadable_memory(tmp_path):
    # Memory is an enhancement; a broken DB must not take Jarvis down.
    broken = tmp_path / "nope" / "memory.db"
    assert build_system_blocks("BASE", memory_db=str(broken))[0].text.startswith("BASE")


def test_user_name_helper(db):
    assert user_name(db) is None
    MemoryStore(db).remember("user_name", "Skander")
    assert user_name(db) == "Skander"
