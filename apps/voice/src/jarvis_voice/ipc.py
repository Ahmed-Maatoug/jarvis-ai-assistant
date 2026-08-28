"""WebSocket client to jarvis-core.

The voice process talks to core over the same `/ws` endpoint the PWA uses.
It sends user_text messages and receives text_delta + final.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import websockets


class CoreClient:
    def __init__(self, url: str = "ws://127.0.0.1:8765/ws") -> None:
        self.url = url
        self._ws: websockets.WebSocketClientProtocol | None = None

    async def connect(self) -> None:
        self._ws = await websockets.connect(self.url, max_size=None)

    async def close(self) -> None:
        if self._ws:
            await self._ws.close()
            self._ws = None

    async def listen(self, wants_audio: bool = False) -> AsyncIterator[dict[str, Any]]:
        """Yield whatever core says unprompted, for as long as the socket lives.

        `send_user` stops reading at "final", so anything arriving between
        requests is never seen. A surface that wants reminders, briefings and
        greetings needs a connection that does nothing but listen — which is
        exactly what the console already does on its own socket.

        `wants_audio` is off by default: a caller that synthesises its own
        speech wants the words, not a stream it would then have to discard.
        """
        assert self._ws is not None, "connect() first"
        await self._ws.send(json.dumps({"type": "hello", "wants_audio": wants_audio}))
        async for raw in self._ws:
            try:
                yield json.loads(raw)
            except json.JSONDecodeError:
                continue

    async def send_user(
        self, text: str, locale: str = "en", said_by: str = ""
    ) -> AsyncIterator[dict[str, Any]]:
        assert self._ws is not None, "connect() first"
        payload = {"type": "user_text", "text": text, "locale": locale}
        if said_by:
            # Only sent when the voice was actually recognised. Absent means
            # "whoever is holding the device", which core treats as Ahmed.
            payload["said_by"] = said_by
        await self._ws.send(json.dumps(payload))
        async for raw in self._ws:
            msg = json.loads(raw)
            yield msg
            if msg.get("type") == "final":
                return
