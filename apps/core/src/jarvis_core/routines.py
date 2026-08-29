"""Things Jarvis does without being asked.

A reminder is text somebody wrote down. A routine is a question Jarvis goes and
answers — what happened overnight, who just sat down, whether the house is in a
state worth mentioning. That difference is the whole gap between a thing you
open and an assistant.

Two rules, both learned the hard way by every product that has tried this:

**Silence is a valid result.** An action returns None when there is nothing
worth saying, and nothing is said. A morning briefing that announces "nothing
to report" every day teaches you to stop listening to briefings, and then the
one that mattered goes unheard too.

**Never fire twice, never skip.** Last-run times are on disk, so a restart
neither replays this morning's briefing nor swallows it. A routine that
double-speaks is worse than one that does not run, because the second is a bug
you notice.

Scheduling deliberately stops at "daily at a time" and "every so often". Cron
syntax is a language to learn for expressiveness nothing here needs.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable

from . import logging as jlog

log = jlog.get(__name__)

STATE = Path("data/routines.json")

@dataclass(frozen=True, slots=True)
class Quiet:
    """Nothing to say, and why.

    Silence is the commonest outcome and the hardest to debug. A greeting that
    never fires looks identical whether the room was dark, the camera was in
    use, or nobody has ever been enrolled -- and the only way to tell was to go
    and check all three by hand, which is exactly what happened.

    Returning None still means "quiet, no reason given". This is for when the
    routine knows.
    """

    reason: str


#: What an action produces. A string is spoken; Quiet explains a silence; None
#: is a silence with nothing to add.
Action = Callable[[], Awaitable["str | Quiet | None"]]


class Schedule:
    """When a routine wants to run."""

    def due(self, now: datetime, last: datetime | None) -> bool:
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class Daily(Schedule):
    hour: int
    minute: int = 0
    #: Weekday numbers, Monday is 0. Empty means every day.
    days: tuple[int, ...] = ()

    def due(self, now: datetime, last: datetime | None) -> bool:
        if self.days and now.weekday() not in self.days:
            return False
        target = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        if now < target:
            return False
        # Already run since the target time today.
        if last is not None and last >= target:
            return False
        # A machine that was off all morning should still get the briefing when
        # it wakes up, but not one from three days ago.
        return now - target < timedelta(hours=6)

    def describe(self) -> str:
        when = f"{self.hour:02d}:{self.minute:02d}"
        return f"daily at {when}" if not self.days else f"{when} on chosen days"


@dataclass(frozen=True, slots=True)
class Every(Schedule):
    seconds: float

    def due(self, now: datetime, last: datetime | None) -> bool:
        return last is None or (now - last).total_seconds() >= self.seconds

    def describe(self) -> str:
        if self.seconds >= 3600:
            return f"every {self.seconds / 3600:.0f}h"
        return f"every {self.seconds / 60:.0f}m"


@dataclass
class Routine:
    id: str
    name: str
    schedule: Schedule
    action: Action
    category: str = "briefing"
    #: Whether this may speak during quiet hours. Almost nothing should.
    urgent: bool = False
    enabled: bool = True
    #: Set when the action raises, so a broken routine reports itself instead
    #: of failing silently every minute forever.
    last_error: str = ""
    #: What happened last time, in words -- "spoke", "quiet: the camera sees
    #: nobody", "failed: ...". The single most useful field when a proactive
    #: feature appears to do nothing.
    last_outcome: str = ""
    runs: int = 0


@dataclass
class RoutineBook:
    """The routines, and when each last ran."""

    routines: list[Routine] = field(default_factory=list)
    _last: dict[str, datetime] = field(default_factory=dict)

    def load(self) -> None:
        if not STATE.is_file():
            return
        try:
            data = json.loads(STATE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        for key, when in data.get("last", {}).items():
            try:
                self._last[key] = datetime.fromisoformat(when)
            except ValueError:
                continue
        for key, enabled in data.get("enabled", {}).items():
            for routine in self.routines:
                if routine.id == key:
                    routine.enabled = bool(enabled)

    def save(self) -> None:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({
            "last": {k: v.isoformat() for k, v in self._last.items()},
            "enabled": {r.id: r.enabled for r in self.routines},
        }, indent=2), encoding="utf-8")

    def due(self, now: datetime | None = None) -> list[Routine]:
        moment = now or datetime.now()
        return [
            r for r in self.routines
            if r.enabled and r.schedule.due(moment, self._last.get(r.id))
        ]

    def mark_ran(self, routine: Routine, now: datetime | None = None) -> None:
        self._last[routine.id] = now or datetime.now()
        routine.runs += 1
        self.save()

    def find(self, routine_id: str) -> Routine | None:
        return next((r for r in self.routines if r.id == routine_id), None)


# -- the routines themselves ----------------------------------------------


async def _tool(package: str, name: str, arguments: dict) -> str:
    """Call an MCP tool in-process.

    These live in the same workspace, so importing the server is both cheaper
    and more reliable than talking to a subprocess that may not be running.
    """
    module = __import__(f"{package}.server", fromlist=["call_tool"])
    result = await module.call_tool(name, arguments)
    return "\n".join(b.text for b in result if getattr(b, "text", ""))


#: Who was seen last time the camera was checked, so a greeting fires on
#: arrival rather than continuously while somebody sits there.
_last_seen: dict[str, datetime] = {}
GREETING_COOLDOWN = timedelta(hours=3)


def recognised(answer: str) -> list[str]:
    """The names in what the camera reported.

    The tool answers "1 face detected: Ahmed 0.72." — a label and a confidence
    per face, with unrecognised people labelled "unknown". Parsed against that
    exact shape rather than by looking for words, because the two failure
    answers ("Nobody detected" and "Cannot check: ...") must both produce no
    names while meaning completely different things.

    Getting this wrong is silent: a greeting that never fires looks identical
    to nobody walking past the camera.
    """
    if not answer or ":" not in answer:
        return []
    head, _, tail = answer.partition(":")
    if "detected" not in head:
        # "Cannot check: the detector is missing" — an error, not an empty
        # room, and certainly not somebody to say good morning to.
        return []

    names: list[str] = []
    for label in tail.strip().rstrip(".").split(","):
        parts = label.strip().split()
        if not parts:
            continue
        who = " ".join(parts[:-1]) if len(parts) > 1 else parts[0]
        if who and who.lower() != "unknown":
            names.append(who)
    return names


async def greet_on_sight() -> str | None:
    """Say hello when somebody the camera knows turns up.

    The cooldown is the whole design. Greeting on every frame where a face is
    present is not a greeting, it is a machine reacting, and it takes about
    four minutes to become unbearable.
    """
    try:
        seen = await _tool("mcp_vision", "who_is_there", {})
    except Exception as exc:  # noqa: BLE001
        return Quiet(f"the camera could not be read: {str(exc)[:80]}")

    names = recognised(seen)
    if not names:
        # Three very different situations that all look like silence, so each
        # says which one it was. A dark room and a broken detector are not the
        # same problem, and neither is a face nobody has enrolled.
        if "cannot check" in seen.lower():
            return Quiet(seen.strip()[:120])
        if "nobody" in seen.lower():
            return Quiet("the camera sees nobody (a dark room looks the same)")
        return Quiet(f"a face was seen but not recognised: {seen.strip()[:80]}")

    now = datetime.now()
    arrived = [n for n in names if now - _last_seen.get(n, datetime.min) > GREETING_COOLDOWN]
    for name in names:
        _last_seen[name] = now
    if not arrived:
        return Quiet(f"already greeted {', '.join(names)} within the last few hours")

    hour = now.hour
    part = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    who = arrived[0] if len(arrived) == 1 else " and ".join(arrived[:2])
    return f"{part}, {who}."


async def morning_brief() -> str | None:
    """The overnight summary, assembled from whatever can answer.

    Each source is wrapped on its own: a briefing that fails entirely because
    one integration is down is a briefing you cannot rely on, and the parts
    that did work were the reason to have it.
    """
    parts: list[str] = []

    for source in (_todays_reminders, _house_overnight, _crypto_overnight):
        try:
            line = await source()
        except Exception as exc:  # noqa: BLE001
            log.warning("routine.source_failed", source=source.__name__, error=str(exc)[:160])
            continue
        if line:
            parts.append(line)

    if not parts:
        # Nothing happened. Saying so every morning is how a briefing becomes
        # something you talk over -- but the log should still know why.
        return Quiet("nothing to report from reminders, the house or trading")
    return " ".join(parts)


async def _todays_reminders() -> str | None:
    from mcp_reminders.store import ReminderStore

    store = ReminderStore("data/reminders.db")
    today = await asyncio.to_thread(getattr(store, "today", store.due))
    if not today:
        return None
    texts = [r.get("text", "") for r in today if r.get("text")]
    if not texts:
        return None
    if len(texts) == 1:
        return f"One thing today: {texts[0]}."
    return f"{len(texts)} things today: " + ", ".join(texts[:4]) + "."


def lights_on(listing: str) -> list[str]:
    """The friendly names of any lights currently on.

    Home Assistant answers one device per line, as
    "light.kitchen  [Kitchen]  = on". Parsed on that shape rather than by
    looking for the word "on", which also appears in plenty of room names.
    """
    found: list[str] = []
    for line in listing.splitlines():
        head, sep, state = line.rpartition("=")
        if not sep or state.strip().lower() != "on":
            continue
        name = head.partition("[")[2].partition("]")[0].strip()
        found.append(name or head.split()[0].strip())
    return found


async def _house_overnight() -> str | None:
    """Anything about the house worth mentioning at breakfast."""
    try:
        listing = await _tool("mcp_homeassistant", "ha_devices", {"domain": "light"})
    except Exception:  # noqa: BLE001
        return None

    on = lights_on(listing)
    if not on:
        return None
    if len(on) == 1:
        # Naming it is the difference between a fact and something you can
        # act on without going to look.
        return f"The {on[0]} light is still on."
    return f"{len(on)} lights are still on: " + ", ".join(on[:4]) + "."


async def _crypto_overnight() -> str | None:
    """Overnight trading, if the empire stack is on this machine.

    Read-only and best-effort. Jarvis reporting on it is useful; Jarvis
    reaching into it is a different decision than this file gets to make.
    """
    ledger = Path.home() / "empire" / "state" / "daily.json"
    if not ledger.is_file():
        return None
    try:
        data = json.loads(ledger.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    pnl = data.get("pnl_usd")
    if pnl is None:
        return None
    direction = "up" if pnl >= 0 else "down"
    return f"Trading is {direction} {abs(float(pnl)):.2f} dollars overnight."


async def house_check() -> str | None:
    """Lights left on late, which is the one nobody notices themselves."""
    now = datetime.now()
    if not (22 <= now.hour or now.hour < 5):
        return Quiet(f"only checks late at night, and it is {now.hour:02d}:00")
    line = await _house_overnight()
    if not line:
        return Quiet("no lights are on, or Home Assistant is unreachable")
    return f"{line} Worth turning off before bed."


def default_routines() -> list[Routine]:
    return [
        Routine(
            id="greet",
            name="Greet whoever the camera recognises",
            schedule=Every(45),
            action=greet_on_sight,
            category="greeting",
        ),
        Routine(
            id="morning",
            name="Morning briefing",
            schedule=Daily(hour=7, minute=30),
            action=morning_brief,
            category="briefing",
        ),
        Routine(
            id="house",
            name="Lights still on late",
            schedule=Every(30 * 60),
            action=house_check,
            category="house",
        ),
    ]


_book: RoutineBook | None = None


def get_book() -> RoutineBook:
    global _book
    if _book is None:
        _book = RoutineBook(routines=default_routines())
        _book.load()
    return _book
