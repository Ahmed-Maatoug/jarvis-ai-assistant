"""Local command matching.

Two failure modes matter and they pull in opposite directions. Matching too
little wastes the whole point — these are the commands said most often, and
routing them through the model costs ~1.8s instead of milliseconds. Matching too
eagerly is worse: this path bypasses the model entirely, so a wrong guess
executes something the user didn't ask for. Anything ambiguous must fall through.
"""

import pytest

from jarvis_core import fastpath


@pytest.mark.parametrize(
    "phrase,intent",
    [
        ("open notepad", "open_app"),
        ("Open Notepad", "open_app"),
        ("launch chrome", "open_app"),
        ("hey jarvis, open calculator", "open_app"),
        ("what time is it", "time"),
        ("time", "time"),
        ("volume up", "volume_up"),
        ("louder", "volume_up"),
        ("mute", "mute"),
        ("next track", "next_track"),
        ("lock the screen", "lock"),
    ],
)
def test_known_commands_match(phrase, intent):
    hit = fastpath.match(phrase)
    assert hit is not None, f"{phrase!r} should be handled locally"
    assert hit.intent == intent


@pytest.mark.parametrize(
    "phrase",
    [
        "open my quarterly report and summarise the revenue",
        "open frobnicator",                 # not an allowlisted app
        "what is the meaning of life",
        "delete everything in downloads",
        "can you open notepad and then write a poem in it",
        "",
        "open " + "x" * 200,                # absurdly long
    ],
)
def test_ambiguous_falls_through_to_the_model(phrase):
    assert fastpath.match(phrase) is None


def test_only_allowlisted_apps_launch():
    # The launch path must never pass an arbitrary string to the shell.
    assert fastpath.match("open notepad").args["path"] == "notepad.exe"
    assert fastpath.match("open evil.exe") is None


def test_trailing_punctuation_and_wake_word_ignored():
    assert fastpath.match("Hey Jarvis, open notepad.") is not None
    assert fastpath.match("okay jarvis volume up") is not None


def test_arabic_open_matches():
    hit = fastpath.match("افتح notepad", locale="ar")
    assert hit is not None and hit.intent == "open_app"


def test_reply_language_follows_locale():
    assert "Opening" in fastpath.match("open notepad", "en").speech
    assert "جارٍ" in fastpath.match("open notepad", "ar").speech


@pytest.mark.asyncio
async def test_execute_reports_tool_failure_rather_than_claiming_success():
    async def failing(_name, _args):
        return "boom", True

    hit = fastpath.match("open notepad")
    assert await fastpath.execute(hit, failing) == "That didn't work."


@pytest.mark.asyncio
async def test_execute_runs_the_right_tool():
    seen = {}

    async def ok(name, args):
        seen.update(name=name, args=args)
        return "", False

    hit = fastpath.match("open notepad")
    speech = await fastpath.execute(hit, ok)
    assert seen["name"] == "open_path"
    assert seen["args"] == {"path": "notepad.exe"}
    assert speech == "Opening notepad."


@pytest.mark.asyncio
async def test_pure_answer_needs_no_tool():
    async def never(_n, _a):
        raise AssertionError("clock should not call a tool")

    hit = fastpath.match("what time is it")
    assert "It's" in await fastpath.execute(hit, never)
