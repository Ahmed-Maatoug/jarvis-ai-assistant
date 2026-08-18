"""Reminders — scheduling, recurrence, and the rules that keep it from becoming noise."""

from datetime import datetime, timedelta

import pytest

from jarvis_core.proactive import ProactiveEngine
from mcp_reminders.server import detect_recurrence, parse_when
from mcp_reminders.store import ReminderStore

NOW = datetime(2026, 8, 17, 14, 30)  # a Monday afternoon


@pytest.fixture
def store(tmp_path):
    return ReminderStore(str(tmp_path / "reminders.db"))


# --- parsing ---

@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("in 20 minutes", NOW + timedelta(minutes=20)),
        ("in 2 hours", NOW + timedelta(hours=2)),
        ("in 3 days", NOW + timedelta(days=3)),
        ("at 19:30", NOW.replace(hour=19, minute=30)),
        ("at 8pm", NOW.replace(hour=20, minute=0)),
    ],
)
def test_parses_common_phrasings(phrase, expected):
    assert parse_when(phrase, NOW) == expected


def test_a_time_already_past_means_tomorrow():
    # 8am on a Monday afternoon can only mean Tuesday.
    assert parse_when("at 8am", NOW) == NOW.replace(hour=8, minute=0) + timedelta(days=1)


def test_tomorrow_is_honoured():
    assert parse_when("tomorrow at 9am", NOW) == datetime(2026, 8, 18, 9, 0)


def test_named_weekday_goes_forward():
    result = parse_when("friday at 10am", NOW)
    assert result.weekday() == 4 and result > NOW


def test_unparseable_time_is_reported_not_guessed():
    assert parse_when("sometime soonish") is None


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("every day at 8am", "daily"),
        ("daily", "daily"),
        ("every weekday at 7:30", "weekdays"),
        ("every week", "weekly"),
        ("every 3 hours", "hourly:3"),
        ("tomorrow at 8am", None),
    ],
)
def test_recurrence_detection(phrase, expected):
    assert detect_recurrence(phrase) == expected


# --- store ---

def test_due_returns_only_what_has_arrived(store):
    store.add("past", NOW - timedelta(minutes=5))
    store.add("future", NOW + timedelta(hours=3))
    due = store.due(NOW)
    assert [d["text"] for d in due] == ["past"]


def test_one_off_deactivates_after_firing(store):
    store.add("take out bins", NOW - timedelta(minutes=1))
    rid = store.due(NOW)[0]["id"]
    store.mark_fired(rid, NOW)
    assert store.due(NOW) == []
    assert store.list() == []


def test_daily_reminder_rolls_forward(store):
    store.add("gym", NOW - timedelta(minutes=1), recurrence="daily")
    rid = store.due(NOW)[0]["id"]
    store.mark_fired(rid, NOW)
    remaining = store.list()
    assert len(remaining) == 1
    assert datetime.strptime(remaining[0]["due_at"], "%Y-%m-%dT%H:%M:%S") > NOW


def test_weekday_recurrence_skips_the_weekend(store):
    friday = datetime(2026, 8, 21, 7, 30)
    store.add("standup", friday, recurrence="weekdays")
    rid = store.list()[0]["id"]
    store.mark_fired(rid, friday + timedelta(minutes=1))
    nxt = datetime.strptime(store.list()[0]["due_at"], "%Y-%m-%dT%H:%M:%S")
    assert nxt.weekday() < 5, "must not land on Saturday or Sunday"


def test_snooze_pushes_it_back(store):
    store.add("stretch", NOW - timedelta(minutes=1))
    rid = store.list()[0]["id"]
    assert "snoozed" in store.snooze(rid, 15)


def test_cancel(store):
    store.add("thing", NOW + timedelta(hours=1))
    rid = store.list()[0]["id"]
    assert "cancelled" in store.cancel(rid)
    assert store.list() == []


def test_reminders_survive_a_restart(store, tmp_path):
    store.add("persisted", NOW + timedelta(hours=1))
    assert len(ReminderStore(str(tmp_path / "reminders.db")).list()) == 1


# --- quiet hours ---

def test_quiet_hours_wrap_midnight():
    engine = ProactiveEngine(quiet_start="23:00", quiet_end="07:30")
    assert engine.in_quiet_hours(datetime(2026, 8, 17, 23, 30))
    assert engine.in_quiet_hours(datetime(2026, 8, 17, 3, 0))
    assert engine.in_quiet_hours(datetime(2026, 8, 17, 7, 0))
    assert not engine.in_quiet_hours(datetime(2026, 8, 17, 12, 0))
    assert not engine.in_quiet_hours(datetime(2026, 8, 17, 22, 0))


def test_quiet_hours_can_be_daytime_range():
    engine = ProactiveEngine(quiet_start="09:00", quiet_end="17:00")
    assert engine.in_quiet_hours(datetime(2026, 8, 17, 12, 0))
    assert not engine.in_quiet_hours(datetime(2026, 8, 17, 20, 0))
