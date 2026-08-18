"""Turn-boundary parsing for the persistent CLI process.

Regression this pins down: a screenshot arrives as a single ~150KB JSON event.
asyncio's StreamReader defaults to a 64KB line cap, so reading it raised
ValueError, the turn was cut short with no text, and the rest of that reply
surfaced during the *next* question — answers appeared shifted by one turn.
"""

import json

from jarvis_core.llm import claude_cli_provider as mod
from jarvis_core.llm.claude_cli_provider import ClaudeCLIProvider
from jarvis_shared import Stop, TextDelta, ToolUseEnd, ToolUseStart, Usage


def _provider():
    return ClaudeCLIProvider(model="sonnet", cli_path="claude", memory_db=None)


def _delta(text):
    return {"type": "stream_event", "event": {
        "type": "content_block_delta", "index": 0,
        "delta": {"type": "text_delta", "text": text}}}


def test_stream_limit_exceeds_a_screenshot_event():
    # A 1280px JPEG screenshot base64s to roughly 150KB; the cap must clear it
    # with room to spare or turns truncate mid-reply.
    assert mod._STREAM_LIMIT > 4 * 1024 * 1024


def test_text_deltas_accumulate():
    p, turn = _provider(), ClaudeCLIProvider._Turn()
    events = [e for d in ("Hello", " there") for e in p._handle(_delta(d), turn)]
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hello", " there"]
    assert turn.saw_text


def test_thinking_deltas_are_not_spoken():
    p, turn = _provider(), ClaudeCLIProvider._Turn()
    out = p._handle({"type": "stream_event", "event": {
        "type": "content_block_delta", "index": 0,
        "delta": {"type": "thinking_delta", "thinking": "hmm"}}}, turn)
    assert out == []
    assert not turn.saw_text


def test_tool_call_is_assembled_from_streamed_json():
    p, turn = _provider(), ClaudeCLIProvider._Turn()
    start = p._handle({"type": "stream_event", "event": {
        "type": "content_block_start", "index": 1,
        "content_block": {"type": "tool_use", "id": "t1", "name": "mcp__pc-control__screenshot"}}}, turn)
    assert isinstance(start[0], ToolUseStart)
    assert start[0].name == "mcp__pc-control__screenshot"

    for frag in ('{"monitor"', ': 0}'):
        p._handle({"type": "stream_event", "event": {
            "type": "content_block_delta", "index": 1,
            "delta": {"type": "input_json_delta", "partial_json": frag}}}, turn)

    end = p._handle({"type": "stream_event", "event": {
        "type": "content_block_stop", "index": 1}}, turn)
    assert isinstance(end[0], ToolUseEnd)
    assert end[0].input == {"monitor": 0}


def test_turn_ends_only_on_result():
    p, turn = _provider(), ClaudeCLIProvider._Turn()
    p._handle(_delta("partial"), turn)
    assert not turn.done, "a turn must not end before its result event"
    p._handle({"type": "result", "subtype": "success", "result": "partial",
               "usage": {"input_tokens": 5, "output_tokens": 9}}, turn)
    assert turn.done
    assert turn.totals["input"] == 5 and turn.totals["output"] == 9


def test_result_text_is_not_duplicated_after_streaming():
    # The result event repeats the full reply; emitting it again would make
    # Jarvis say everything twice.
    p, turn = _provider(), ClaudeCLIProvider._Turn()
    p._handle(_delta("Seventy-two."), turn)
    out = p._handle({"type": "result", "result": "Seventy-two."}, turn)
    assert not [e for e in out if isinstance(e, TextDelta)]


def test_result_text_used_when_nothing_streamed():
    p, turn = _provider(), ClaudeCLIProvider._Turn()
    out = p._handle({"type": "result", "result": "Fallback."}, turn)
    assert [e.text for e in out if isinstance(e, TextDelta)] == ["Fallback."]


def test_error_result_is_flagged():
    p, turn = _provider(), ClaudeCLIProvider._Turn()
    p._handle({"type": "result", "is_error": True, "result": "rate limited"}, turn)
    assert turn.stop_reason == "error"
    assert "rate limited" in (turn.error_text or "")


def test_session_id_captured_from_init():
    p, turn = _provider(), ClaudeCLIProvider._Turn()
    p._handle({"type": "system", "subtype": "init", "session_id": "abc-1"}, turn)
    assert p._session_id == "abc-1"


def test_large_event_parses(tmp_path):
    # Roughly the size of a real screenshot payload.
    p, turn = _provider(), ClaudeCLIProvider._Turn()
    big = "A" * 200_000
    line = json.dumps(_delta(big))
    assert len(line) > 64 * 1024
    out = p._handle(json.loads(line), turn)
    assert isinstance(out[0], TextDelta) and len(out[0].text) == 200_000
