"""Tests for the things Jarvis does without being asked.

Proactive features fail in a way ordinary features do not: silently. A routine
that calls a tool which does not exist raises, gets caught, returns nothing,
and looks exactly like a quiet morning — forever. Both real bugs found while
building this were that shape, so most of what is here exists to make silence
distinguishable from breakage.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest
from jarvis_core import routines as R


@pytest.fixture(autouse=True)
def state_file(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "STATE", tmp_path / "routines.json")
    monkeypatch.setattr(R, "_last_seen", {})


def run(coro):
    return asyncio.run(coro)


# -- the tools the routines depend on actually existing --------------------


@pytest.mark.parametrize(
    "package,tool",
    [
        ("mcp_vision", "who_is_there"),
        ("mcp_homeassistant", "ha_devices"),
    ],
)
def test_the_tools_routines_call_are_really_there(package, tool):
    """A routine calling a tool that does not exist is invisible.

    It raises, the guard catches it, the routine returns None, and that is
    indistinguishable from "nothing to report". The morning briefing called
    `list_entities` for a while; the real tool is `ha_devices`, and nothing
    anywhere said so.
    """
    module = __import__(f"{package}.server", fromlist=["list_tools"])
    names = {t.name for t in asyncio.run(module.list_tools())}
    assert tool in names, (
        f"{package} has no tool called {tool!r} — the routine that calls it "
        f"will fail silently forever. It has: {sorted(names)}"
    )


# -- reading what those tools answer ---------------------------------------


@pytest.mark.parametrize(
    "answer,expected",
    [
        ("1 face detected: Ahmed 0.72.", ["Ahmed"]),
        ("2 faces detected: Ahmed 0.72, unknown 0.31.", ["Ahmed"]),
        ("2 faces detected: Ahmed 0.72, Sara 0.66.", ["Ahmed", "Sara"]),
        ("1 face detected: unknown 0.20.", []),
        ("Nobody detected in front of the camera.", []),
        ("", []),
    ],
)
def test_faces_are_read_out_of_the_real_answer(answer, expected):
    assert R.recognised(answer) == expected


def test_a_broken_camera_is_not_an_empty_room():
    # "Cannot check" and "nobody there" must not collapse into the same thing.
    # One means say nothing; the other would mean greeting an empty chair.
    assert R.recognised("Cannot check: the face detector is not installed.") == []


@pytest.mark.parametrize(
    "listing,expected",
    [
        ("light.kitchen  [Kitchen]  = on", ["Kitchen"]),
        ("light.kitchen  [Kitchen]  = off", []),
        ("light.a  [Hall]  = on\nlight.b  [Porch]  = off\nlight.c  [Shed]  = on",
         ["Hall", "Shed"]),
        ("(no matching devices)", []),
        ("", []),
    ],
)
def test_lights_are_read_out_of_the_real_answer(listing, expected):
    assert R.lights_on(listing) == expected


def test_a_room_whose_name_ends_in_on_is_not_a_light_left_on():
    # "Kitchen" ends in "en", but plenty of rooms do end in "on" — Salon,
    # Basement Annexon, anything. Matching the state field rather than the end
    # of the line is what keeps that from being a false alarm every morning.
    assert R.lights_on("light.salon  [Salon]  = off") == []


# -- scheduling -------------------------------------------------------------


def test_a_daily_routine_fires_once_past_its_time():
    daily = R.Daily(hour=7, minute=30)
    assert daily.due(datetime(2026, 8, 28, 7, 31), None)
    assert not daily.due(datetime(2026, 8, 28, 7, 29), None)


def test_a_daily_routine_does_not_fire_twice():
    # Firing twice is worse than not firing: the second one is a bug you
    # notice at seven thirty in the morning.
    daily = R.Daily(hour=7, minute=30)
    already = datetime(2026, 8, 28, 7, 30, 10)
    assert not daily.due(datetime(2026, 8, 28, 7, 45), already)


def test_a_daily_routine_catches_up_after_a_late_start_but_not_forever():
    # A machine switched on at ten should still get the morning briefing. One
    # switched on at midnight should not get this morning's.
    daily = R.Daily(hour=7, minute=30)
    assert daily.due(datetime(2026, 8, 28, 10, 0), None)
    assert not daily.due(datetime(2026, 8, 28, 20, 0), None)


def test_a_daily_routine_honours_chosen_days():
    weekdays = R.Daily(hour=7, minute=30, days=(0, 1, 2, 3, 4))
    saturday = datetime(2026, 8, 29, 8, 0)
    assert saturday.weekday() == 5
    assert not weekdays.due(saturday, None)


def test_an_interval_routine_waits_out_its_interval():
    every = R.Every(45)
    now = datetime(2026, 8, 28, 12, 0)
    assert every.due(now, None)
    assert not every.due(now, now - timedelta(seconds=10))
    assert every.due(now, now - timedelta(seconds=60))


# -- the book ---------------------------------------------------------------


def test_last_run_survives_a_restart():
    # Otherwise every restart replays the morning briefing, which is the
    # fastest way to make somebody turn the whole feature off.
    async def act():
        return "hello"

    book = R.RoutineBook(routines=[
        R.Routine(id="x", name="x", schedule=R.Daily(7, 30), action=act),
    ])
    book.mark_ran(book.find("x"))

    again = R.RoutineBook(routines=[
        R.Routine(id="x", name="x", schedule=R.Daily(7, 30), action=act),
    ])
    again.load()
    assert "x" in again._last


def test_a_disabled_routine_is_never_due():
    async def act():
        return "hello"

    book = R.RoutineBook(routines=[
        R.Routine(id="x", name="x", schedule=R.Every(0), action=act, enabled=False),
    ])
    assert book.due() == []


def test_being_switched_off_survives_a_restart():
    async def act():
        return "hello"

    book = R.RoutineBook(routines=[
        R.Routine(id="x", name="x", schedule=R.Every(0), action=act),
    ])
    book.find("x").enabled = False
    book.save()

    again = R.RoutineBook(routines=[
        R.Routine(id="x", name="x", schedule=R.Every(0), action=act),
    ])
    again.load()
    assert again.find("x").enabled is False


def test_every_shipped_routine_is_wired_up_correctly():
    for routine in R.default_routines():
        assert routine.id and routine.name
        assert routine.schedule.describe()
        assert asyncio.iscoroutinefunction(routine.action), (
            f"{routine.id} must be async or the loop will block on it"
        )


# -- greeting behaviour -----------------------------------------------------


def test_a_greeting_does_not_repeat_while_somebody_sits_there(monkeypatch):
    """The cooldown is the whole design.

    Greeting on every check where a face is present is not a greeting, it is a
    machine reacting, and it takes about four minutes to become unbearable.
    """
    async def camera(package, tool, arguments):
        return "1 face detected: Ahmed 0.72."

    monkeypatch.setattr(R, "_tool", camera)

    assert isinstance(run(R.greet_on_sight()), str), "should greet somebody who just arrived"
    # Silence now carries a reason, so "did not speak" is the thing to assert
    # rather than any particular way of representing nothing.
    assert not isinstance(run(R.greet_on_sight()), str), "should not greet them again"
    assert not isinstance(run(R.greet_on_sight()), str)


def test_somebody_returning_later_is_greeted_again(monkeypatch):
    async def camera(package, tool, arguments):
        return "1 face detected: Ahmed 0.72."

    monkeypatch.setattr(R, "_tool", camera)
    assert run(R.greet_on_sight())

    # Come back after the cooldown.
    R._last_seen["Ahmed"] = datetime.now() - R.GREETING_COOLDOWN - timedelta(minutes=1)
    assert run(R.greet_on_sight())


def test_nobody_there_means_nothing_said(monkeypatch):
    async def camera(package, tool, arguments):
        return "Nobody detected in front of the camera."

    monkeypatch.setattr(R, "_tool", camera)
    assert not isinstance(run(R.greet_on_sight()), str)


def test_a_camera_that_errors_says_nothing_rather_than_guessing(monkeypatch):
    async def camera(package, tool, arguments):
        raise RuntimeError("camera is unplugged")

    monkeypatch.setattr(R, "_tool", camera)
    outcome = run(R.greet_on_sight())
    assert not isinstance(outcome, str)
    # And it says the camera broke rather than pretending the room was empty.
    assert isinstance(outcome, R.Quiet) and "camera" in outcome.reason


# -- the briefing -----------------------------------------------------------


def test_a_briefing_with_nothing_to_report_stays_quiet(monkeypatch):
    """Silence is a valid result, and the most important one.

    A briefing that announces "nothing to report" every morning teaches you to
    talk over briefings, and then the one that mattered goes unheard.
    """
    async def nothing():
        return None

    monkeypatch.setattr(R, "_todays_reminders", nothing)
    monkeypatch.setattr(R, "_house_overnight", nothing)
    monkeypatch.setattr(R, "_crypto_overnight", nothing)
    assert not isinstance(run(R.morning_brief()), str)


def test_one_broken_source_does_not_lose_the_whole_briefing(monkeypatch):
    async def broken():
        raise RuntimeError("home assistant is down")

    async def working():
        return "One thing today: call the dentist."

    async def nothing():
        return None

    monkeypatch.setattr(R, "_todays_reminders", working)
    monkeypatch.setattr(R, "_house_overnight", broken)
    monkeypatch.setattr(R, "_crypto_overnight", nothing)

    said = run(R.morning_brief())
    assert said and "dentist" in said, "the parts that worked were the reason to have it"


# -- explaining a silence ---------------------------------------------------


def test_a_dark_room_says_so_rather_than_saying_nothing(monkeypatch):
    """The case that prompted this.

    A greeting that never fires looks identical whether the room was dark, the
    camera was in use, or nobody has ever been enrolled. Checking which took
    going and testing all three by hand.
    """
    async def camera(package, tool, arguments):
        return "Nobody detected in front of the camera."

    monkeypatch.setattr(R, "_tool", camera)
    outcome = run(R.greet_on_sight())
    assert isinstance(outcome, R.Quiet)
    assert "nobody" in outcome.reason.lower()


def test_a_broken_camera_reports_differently_from_an_empty_room(monkeypatch):
    async def camera(package, tool, arguments):
        return "Cannot check: the face detector is not installed."

    monkeypatch.setattr(R, "_tool", camera)
    outcome = run(R.greet_on_sight())
    assert isinstance(outcome, R.Quiet)
    assert "cannot check" in outcome.reason.lower()


def test_an_unrecognised_face_is_distinguished_from_no_face(monkeypatch):
    # Somebody is there but nobody is enrolled — a completely different fix
    # from a dark room, and it used to look the same.
    async def camera(package, tool, arguments):
        return "1 face detected: unknown 0.20."

    monkeypatch.setattr(R, "_tool", camera)
    outcome = run(R.greet_on_sight())
    assert isinstance(outcome, R.Quiet)
    assert "not recognised" in outcome.reason


def test_a_cooldown_silence_explains_itself(monkeypatch):
    async def camera(package, tool, arguments):
        return "1 face detected: Ahmed 0.72."

    monkeypatch.setattr(R, "_tool", camera)
    assert isinstance(run(R.greet_on_sight()), str)
    outcome = run(R.greet_on_sight())
    assert isinstance(outcome, R.Quiet)
    assert "already greeted" in outcome.reason


def test_a_quiet_briefing_still_says_why(monkeypatch):
    async def nothing():
        return None

    for source in ("_todays_reminders", "_house_overnight", "_crypto_overnight"):
        monkeypatch.setattr(R, source, nothing)
    outcome = run(R.morning_brief())
    assert isinstance(outcome, R.Quiet) and outcome.reason


def test_speaking_still_returns_a_plain_string(monkeypatch):
    # Quiet is for silence. A routine with something to say must not be wrapped
    # in anything the announcer would have to unwrap.
    async def camera(package, tool, arguments):
        return "1 face detected: Ahmed 0.72."

    monkeypatch.setattr(R, "_tool", camera)
    assert isinstance(run(R.greet_on_sight()), str)
