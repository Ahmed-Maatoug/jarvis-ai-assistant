"""Announce background work when it finishes.

The mcp-tasks server runs the work; this watches for completions and pushes
them to whoever is connected, so a result arrives on its own rather than
waiting for you to think to ask. That unprompted "I've finished that" is most
of what makes it feel like an agent instead of a task queue.
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from . import logging as jlog

log = jlog.get(__name__)

Announcer = Callable[[dict[str, Any]], Awaitable[None]]

POLL_SECONDS = 3.0


class TaskWatcher:
    def __init__(self, db_path: str = "data/tasks.db") -> None:
        self._db_path = db_path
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

    async def _loop(self) -> None:
        try:
            from mcp_tasks.store import TaskStore
        except ImportError:
            log.info("tasks.watcher_disabled", why="mcp-tasks not installed")
            return

        store = TaskStore(self._db_path)
        while True:
            try:
                await asyncio.sleep(POLL_SECONDS)
                if not self._listeners:
                    continue
                # Reading marks them announced, so this must only run when
                # somebody is actually listening — otherwise a result finishing
                # while nothing is connected would be silently swallowed.
                for task in await asyncio.to_thread(store.take_unannounced):
                    await self._announce(task)
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("tasks.watch_failed", error=str(exc)[:200])

    async def _announce(self, task: dict[str, Any]) -> None:
        ok = task.get("status") == "done"
        title = task.get("title") or "that task"
        body = (task.get("result") if ok else task.get("error")) or ""
        speech = (
            f"Finished {title}. {body}".strip()
            if ok
            else f"I couldn't finish {title}. {body}".strip()
        )
        payload = {
            "id": task.get("id"),
            "title": title,
            "status": task.get("status"),
            "speech": speech[:1200],
            "detail": body,
        }
        log.info("tasks.announced", task=task.get("id"), status=task.get("status"))
        for fn in list(self._listeners):
            try:
                await fn(payload)
            except Exception:  # noqa: BLE001
                self._listeners.discard(fn)


_watcher: TaskWatcher | None = None


def get_watcher(db_path: str = "data/tasks.db") -> TaskWatcher:
    global _watcher
    if _watcher is None:
        _watcher = TaskWatcher(db_path)
    return _watcher
