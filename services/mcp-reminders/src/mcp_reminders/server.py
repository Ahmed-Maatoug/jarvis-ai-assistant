"""mcp-reminders — the part of Jarvis that speaks first.

Everything else waits to be asked. This is what lets him raise something on his
own: a reminder coming due, a routine, a nudge you asked for earlier.

Natural language times are resolved here rather than left to the model, so
"tomorrow at 8" lands on an actual timestamp instead of whatever the model
guesses the current date is.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import datetime, timedelta

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .store import ReminderStore

app = Server("mcp-reminders")
store = ReminderStore(os.environ.get("JARVIS_REMINDERS_DB", "data/reminders.db"))

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def parse_when(text: str, now: datetime | None = None) -> datetime | None:
    """Turn a phrase like 'tomorrow at 8pm' or 'in 20 minutes' into a datetime."""
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    t = text.strip().lower()

    if m := re.search(r"in\s+(\d+)\s*(min|minute|minutes|hour|hours|day|days)", t):
        n = int(m.group(1))
        unit = m.group(2)
        if unit.startswith("min"):
            return now + timedelta(minutes=n)
        if unit.startswith("hour"):
            return now + timedelta(hours=n)
        return now + timedelta(days=n)

    hour = minute = None
    if m := re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)?", t):
        hour, minute = int(m.group(1)), int(m.group(2))
        if m.group(3) == "pm" and hour < 12:
            hour += 12
        if m.group(3) == "am" and hour == 12:
            hour = 0
    elif m := re.search(r"\b(\d{1,2})\s*(am|pm)\b", t):
        hour, minute = int(m.group(1)), 0
        if m.group(2) == "pm" and hour < 12:
            hour += 12
        if m.group(2) == "am" and hour == 12:
            hour = 0

    if hour is None:
        return None

    target = now.replace(hour=hour, minute=minute)

    if "tomorrow" in t:
        return target + timedelta(days=1)
    for i, name in enumerate(_WEEKDAYS):
        if name in t:
            ahead = (i - now.weekday()) % 7 or 7
            return target + timedelta(days=ahead)

    # A time already past today means they meant tomorrow.
    if target <= now:
        target += timedelta(days=1)
    return target


def detect_recurrence(text: str) -> str | None:
    t = text.lower()
    if re.search(r"every\s+(\d+)\s*hours?", t):
        n = re.search(r"every\s+(\d+)\s*hours?", t).group(1)
        return f"hourly:{n}"
    if "every hour" in t or "hourly" in t:
        return "hourly:1"
    if "every weekday" in t or "weekdays" in t:
        return "weekdays"
    if "every week" in t or "weekly" in t:
        return "weekly"
    if "every day" in t or "daily" in t or "each day" in t:
        return "daily"
    return None


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="set_reminder",
            description=(
                "Schedule something to raise with the user later, on your own. Handles "
                "one-offs and repeats. Use for anything they ask to be reminded of — "
                "meals, gym, appointments, medication, taking a break. "
                "Say the time in plain words ('tomorrow at 8am', 'in 20 minutes', "
                "'every weekday at 7:30') and it is resolved for you."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "What to say when it fires."},
                    "when": {"type": "string", "description": "e.g. 'in 20 minutes', 'tomorrow at 8am'"},
                    "category": {
                        "type": "string",
                        "description": "meal, gym, medication, work, sleep, general",
                    },
                },
                "required": ["text", "when"],
            },
        ),
        Tool(
            name="list_reminders",
            description="What is currently scheduled.",
            inputSchema={
                "type": "object",
                "properties": {"include_done": {"type": "boolean"}},
            },
        ),
        Tool(
            name="cancel_reminder",
            description="Cancel a reminder by its id.",
            inputSchema={
                "type": "object",
                "properties": {"reminder_id": {"type": "integer"}},
                "required": ["reminder_id"],
            },
        ),
        Tool(
            name="snooze_reminder",
            description="Push a reminder back by some minutes.",
            inputSchema={
                "type": "object",
                "properties": {
                    "reminder_id": {"type": "integer"},
                    "minutes": {"type": "integer"},
                },
                "required": ["reminder_id", "minutes"],
            },
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "set_reminder":
        when = parse_when(arguments["when"])
        if when is None:
            result = (
                f"couldn't work out a time from {arguments['when']!r} — "
                "try 'in 20 minutes', 'at 19:30', or 'tomorrow at 8am'"
            )
        else:
            result = store.add(
                arguments["text"],
                when,
                detect_recurrence(arguments["when"]) or detect_recurrence(arguments["text"]),
                arguments.get("category", "general"),
            )
    elif name == "list_reminders":
        items = store.list(bool(arguments.get("include_done")))
        result = json.dumps(items, ensure_ascii=False, indent=2) if items else "(nothing scheduled)"
    elif name == "cancel_reminder":
        result = store.cancel(int(arguments["reminder_id"]))
    elif name == "snooze_reminder":
        result = store.snooze(int(arguments["reminder_id"]), int(arguments["minutes"]))
    else:
        result = f"[unknown tool: {name}]"
    return [TextContent(type="text", text=result)]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
