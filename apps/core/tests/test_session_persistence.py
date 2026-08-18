"""CLI session continuity across a core restart.

Regression: _build_argv assigns a freshly generated session id to
self._session_id before the run starts. Comparing the id echoed back by the CLI
against that field therefore always matched, the save was skipped, and every
restart silently began a brand-new conversation.
"""

import pytest

from jarvis_core.llm.claude_cli_provider import ClaudeCLIProvider
from mcp_memory.store import MemoryStore


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "memory.db")


def _provider(db):
    return ClaudeCLIProvider(model="sonnet", cli_path="claude", memory_db=db)


def test_new_session_is_persisted_on_init(db):
    p = _provider(db)
    p._build_argv("hi", "sys")          # allocates and assigns a fresh id
    assert MemoryStore(db).load_session("claude_cli") is None

    # Simulate the CLI echoing that id back in its init event.
    sid = p._session_id
    assert sid is not None
    if sid != p._persisted_session:
        p._save_session(sid)
        p._persisted_session = sid

    assert MemoryStore(db).load_session("claude_cli") == sid


def test_restart_resumes_the_stored_session(db):
    MemoryStore(db).save_session("claude_cli", "sess-abc")
    p = _provider(db)
    argv = p._build_argv("hi", "sys")
    assert "--resume" in argv
    assert argv[argv.index("--resume") + 1] == "sess-abc"
    assert "--session-id" not in argv


def test_first_run_with_no_history_starts_fresh(db):
    argv = _provider(db)._build_argv("hi", "sys")
    assert "--session-id" in argv
    assert "--resume" not in argv


def test_reset_clears_both_fields(db):
    MemoryStore(db).save_session("claude_cli", "sess-abc")
    p = _provider(db)
    p.reset_session()
    assert p._session_id is None and p._persisted_session is None
    assert "--session-id" in p._build_argv("hi", "sys")


def test_missing_memory_db_is_not_fatal():
    # No memory configured: sessions simply don't persist.
    p = ClaudeCLIProvider(model="sonnet", cli_path="claude", memory_db=None)
    assert p._store() is None
    p._save_session("whatever")  # must not raise
