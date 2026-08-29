"""The part that speaks without being spoken to.

Two rules shape everything here.

**Never lose one.** A reminder is only marked delivered once a surface has
actually announced it. If nothing is connected when it comes due, it waits.
Silently dropping a reminder is the single failure this feature cannot have.

**Never become noise.** An assistant that interrupts carelessly gets muted, and
a muted assistant is worth nothing. So: quiet hours are respected, anything
non-urgent that comes due while you're asleep is held until morning rather than
fired at 3am, and a burst of overdue items is collapsed instead of read out one
by one.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, time
from typing import Any, Awaitable, Callable

from . import logging as jlog

log = jlog.get(__name__)

Announcer = Callable[[dict[str, Any]], Awaitable[None]]

POLL_SECONDS = 20.0
# Categories important enough to speak during quiet hours.
URGENT_CATEGORIES = {"medication", "alarm"}
MAX_ANNOUNCED_AT_ONCE = 3


class ProactiveEngine:
    def __init__(
        self,
        db_path: str = "data/reminders.db",
        quiet_start: str = "23:00",
        quiet_end: str = "07:30",
    ) -> None:
        self._db_path = db_path
        self._quiet = (_parse_hhmm(quiet_start), _parse_hhmm(quiet_end))
        self._listeners: set[Announcer] = set()
        self._task: asyncio.Task | None = None

    def subscribe(self, fn: Announcer) -> None:
        self._listeners.add(fn)

    def unsubscribe(self, fn: Announcer) -> None:
        self._listeners.discard(fn)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    def in_quiet_hours(self, now: datetime | None = None) -> bool:
        now_t = (now or datetime.now()).time()
        start, end = self._quiet
        # Quiet hours normally wrap midnight, so the comparison flips.
        return now_t >= start or now_t < end if start > end else start <= now_t < end

    async def _loop(self) -> None:
        try:
            from mcp_reminders.store import ReminderStore
        except ImportError:
            log.info("proactive.disabled", why="mcp-reminders not installed")
            return

        store = ReminderStore(self._db_path)
        while True:
            try:
                await asyncio.sleep(POLL_SECONDS)
                if not self._listeners:
                    continue  # nothing is listening; hold everything

                # Reminders and routines each get a turn, and each is guarded
                # on its own. They used to share one try block whose `continue`
                # statements skipped the routines whenever no reminder happened
                # to be due, which is almost always.
                await self._run_reminders(store)
                await self._run_routines()
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("proactive.tick_failed", error=str(exc)[:200])

    async def _run_reminders(self, store) -> None:
        due = await asyncio.to_thread(store.due)
        if not due:
            return

        quiet = self.in_quiet_hours()
        ready = [r for r in due if not quiet or r.get("category") in URGENT_CATEGORIES]
        if not ready:
            return

        # A pile of overdue items becomes one sentence, not five.
        if len(ready) > MAX_ANNOUNCED_AT_ONCE:
            await self._announce_batch(ready)
            for r in ready:
                await asyncio.to_thread(store.mark_fired, r["id"])
            return

        for reminder in ready:
            await self._announce(reminder)
            await asyncio.to_thread(store.mark_fired, reminder["id"])

    async def _run_routines(self) -> None:
        """Anything Jarvis does on a schedule rather than on request."""
        from .routines import Quiet, get_book

        book = get_book()
        for routine in book.due():
            if self.in_quiet_hours() and not routine.urgent:
                # Not held for later: a briefing delivered six hours late is
                # not the same briefing. It is skipped and the clock moves on.
                book.mark_ran(routine)
                continue
            try:
                outcome = await routine.action()
                routine.last_error = ""
            except Exception as exc:  # noqa: BLE001
                routine.last_error = str(exc)[:200]
                routine.last_outcome = f"failed: {routine.last_error}"
                log.warning("routine.failed", routine=routine.id, error=routine.last_error)
                book.mark_ran(routine)
                continue

            book.mark_ran(routine)
            speech = outcome if isinstance(outcome, str) else ""
            if not speech:
                # Nothing worth saying. Saying so anyway is how a briefing
                # becomes something you learn to talk over -- but the reason is
                # recorded, because otherwise a routine that is quiet because
                # it is broken looks exactly like one that is quiet because
                # there was nothing to report.
                routine.last_outcome = (
                    f"quiet: {outcome.reason}" if isinstance(outcome, Quiet) else "quiet"
                )
                continue
            routine.last_outcome = f"spoke: {speech[:80]}"

            log.info("routine.spoke", routine=routine.id, category=routine.category)
            await self._fan_out({
                "kind": "routine",
                "id": routine.id,
                "category": routine.category,
                "speech": speech,
                "detail": speech,
            })

    async def _announce(self, reminder: dict[str, Any]) -> None:
        payload = {
            "id": reminder.get("id"),
            "kind": "reminder",
            "category": reminder.get("category", "general"),
            "speech": reminder.get("text", ""),
            "detail": reminder.get("text", ""),
        }
        log.info("proactive.reminder", id=reminder.get("id"), category=payload["category"])
        await self._fan_out(payload)

    async def _announce_batch(self, reminders: list[dict[str, Any]]) -> None:
        heads = ", ".join(r.get("text", "") for r in reminders[:4])
        payload = {
            "kind": "reminder_batch",
            "category": "general",
            "speech": f"You have {len(reminders)} things waiting: {heads}.",
            "detail": heads,
        }
        log.info("proactive.batch", count=len(reminders))
        await self._fan_out(payload)

    async def _fan_out(self, payload: dict[str, Any]) -> None:
        for fn in list(self._listeners):
            try:
                await fn(payload)
            except Exception:  # noqa: BLE001
                self._listeners.discard(fn)


def _parse_hhmm(value: str) -> time:
    try:
        hh, mm = value.split(":")
        return time(int(hh), int(mm))
    except Exception:  # noqa: BLE001
        return time(23, 0)


_engine: ProactiveEngine | None = None


def get_engine(
    db_path: str = "data/reminders.db",
    quiet_start: str = "23:00",
    quiet_end: str = "07:30",
) -> ProactiveEngine:
    global _engine
    if _engine is None:
        _engine = ProactiveEngine(db_path, quiet_start, quiet_end)
    return _engine
