"""Tests for the permission gate on spoken requests.

Ahmed asked for this directly: if a friend is talking and asks Jarvis to do
something, Jarvis should check with him rather than just doing it.

The rules themselves are tested in test_discord_authority. What matters here is
that they reach the voice path at all — that an unrecognised speaker is treated
as a stranger, that an unattributed request is still treated as Ahmed's, and
that the answer to "should I?" is only read when he is the one answering.
"""

from __future__ import annotations

import pytest
from jarvis_core.safety.authority import (
    Request,
    Verdict,
    approval_prompt,
    judge,
    read_answer,
)


def spoken(text: str, by: str = "", owner: str = "Ahmed") -> Request:
    """Build the request the way ws.py does from a transcription."""
    is_owner = not by or by.lower() == owner.lower()
    return Request(text=text, user_id=0, display_name=by, is_owner=is_owner)


# ------------------------------------------------- who the microphone heard


def test_an_unattributed_request_is_treated_as_ahmeds():
    # The console and the phone cannot tell who is holding them, and refusing
    # to act on every untagged request would make Jarvis useless at a keyboard.
    verdict, _ = judge(spoken("delete the downloads folder", by=""))
    assert verdict is Verdict.ALLOW


def test_a_request_recognised_as_ahmed_is_allowed():
    verdict, _ = judge(spoken("delete the downloads folder", by="Ahmed"))
    assert verdict is Verdict.ALLOW


def test_the_name_match_ignores_case():
    verdict, _ = judge(spoken("delete everything", by="ahmed"))
    assert verdict is Verdict.ALLOW


def test_a_recognised_friend_asking_for_an_action_waits():
    verdict, reason = judge(spoken("turn off the lights", by="Sami"))
    assert verdict is Verdict.ASK_OWNER
    assert "Ahmed" in reason


def test_an_unrecognised_voice_is_treated_as_a_stranger():
    # Speaker recognition returning a name it does not know is the same
    # situation as a friend: somebody who is not Ahmed is talking.
    verdict, _ = judge(spoken("restart the computer", by="unknown"))
    assert verdict is Verdict.ASK_OWNER


def test_a_friend_can_still_ask_ordinary_questions():
    verdict, _ = judge(spoken("what time is it", by="Sami"))
    assert verdict is Verdict.ALLOW


def test_a_friend_cannot_ask_about_private_things():
    verdict, reason = judge(spoken("what is his wallet balance", by="Sami"))
    assert verdict is Verdict.REFUSE
    assert reason


# ------------------------------------------------------- answering the ask


@pytest.mark.parametrize("answer,expected", [("yes", True), ("no", False), ("go ahead", True)])
def test_ahmed_can_answer_out_loud(answer, expected):
    assert read_answer(answer) is expected


def test_talking_about_something_else_does_not_answer_it():
    # He is usually mid-conversation. "Yes, I was telling Sami about that"
    # must not be read as approval of a pending request.
    assert read_answer("yes I was telling Sami about that") is None


def test_the_question_names_who_asked_and_what_for():
    request = spoken("turn off the lights", by="Sami")
    _, reason = judge(request)
    prompt = approval_prompt(request, reason)
    assert "Sami" in prompt
    assert "turn off the lights" in prompt


# -------------------------------------------------- the surfaces agree


def test_discord_and_voice_use_the_same_rules():
    # The bot re-exports core's copy rather than keeping its own, so a request
    # cannot be refused when spoken and allowed when typed.
    from jarvis_discord.authority import judge as discord_judge

    assert discord_judge is judge


def test_the_gate_runs_before_a_tool_is_chosen():
    # judge() takes raw phrasing, not a tool name. By the time the model has
    # picked a tool, who asked is long gone.
    import inspect

    params = inspect.signature(judge).parameters
    assert list(params) == ["request"]
