"""WebSocket for the PWA console and the desktop voice client.

Protocol
  -> {"type":"hello","wants_audio":true,"locale":"en"}
  -> {"type":"user_text","text":"...","locale":"en"}
  <- {"type":"text_delta","text":"..."}
  <- {"type":"audio","seq":0,"mime":"audio/mpeg","b64":"..."}   (if wants_audio)
  <- {"type":"confirmation_request","req":{...}}
  -> {"type":"confirmation_response","id":"...","decision":"approve"}
  <- {"type":"final","text":"...","input_tokens":n,"output_tokens":n}

Audio is opt-in per connection: the phone wants it, but the desktop voice
client synthesizes locally and would otherwise play every reply twice.

Sentences are synthesized as they complete rather than at the end of the reply,
so playback starts about a second in instead of after the full response.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from jarvis_shared import ConfirmationRequest, SentenceBuffer
from starlette.websockets import WebSocketState

from .. import logging as jlog
from ..orchestrator import Orchestrator
from ..proactive import get_engine
from ..tasks import get_watcher
from ..voice.tts import detect_language, get_tts
from .skills import record as skills_record

# Languages the voice may switch into mid-reply. Kept in step with
# voice.stt.allowed_languages in config.
ALLOWED_SPEECH_LANGS = ("en", "ar", "fr", "it", "es", "de")

log = jlog.get(__name__)
router = APIRouter()

_state: dict[str, Any] = {}


def set_orchestrator(orch: Orchestrator) -> None:
    _state["orchestrator"] = orch


class WSHub:
    def __init__(self) -> None:
        self.pending: dict[str, asyncio.Future[str]] = {}

    def confirm_callback(self, ws: WebSocket):
        async def _confirm(req: ConfirmationRequest) -> str:
            fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()
            self.pending[req.id] = fut
            await ws.send_json({"type": "confirmation_request", "req": req.model_dump(mode="json")})
            try:
                return await asyncio.wait_for(fut, timeout=120)
            except asyncio.TimeoutError:
                return "deny"
            finally:
                self.pending.pop(req.id, None)

        return _confirm

    def resolve(self, req_id: str, decision: str) -> None:
        fut = self.pending.get(req_id)
        if fut and not fut.done():
            fut.set_result(decision)


hub = WSHub()


class ClientRegistry:
    """Every connected surface, so one conversation can span several screens.

    You speak into your phone and watch the answer land on the TV. That means
    transcript events go to everyone, while audio goes to exactly one device —
    otherwise the same sentence plays twice, a fraction of a second apart,
    which sounds far worse than either device alone.

    A TV wins the audio when present: it is the better speaker and the one you
    are facing.
    """

    def __init__(self) -> None:
        self._clients: dict[WebSocket, str] = {}  # ws -> role

    def add(self, ws: WebSocket, role: str) -> None:
        self._clients[ws] = role

    def remove(self, ws: WebSocket) -> None:
        self._clients.pop(ws, None)

    def set_role(self, ws: WebSocket, role: str) -> None:
        if ws in self._clients:
            self._clients[ws] = role

    @staticmethod
    def _alive(ws: WebSocket) -> bool:
        return ws.client_state == WebSocketState.CONNECTED

    def prune(self) -> None:
        """Drop sockets that have gone away without a clean disconnect."""
        for ws in [w for w in self._clients if not self._alive(w)]:
            self._clients.pop(ws, None)

    def audio_target(self, requester: WebSocket | None = None) -> WebSocket | None:
        """Which surface should speak.

        A live TV wins — it's the better speaker and the one being watched.
        Otherwise the answer goes back to whoever asked.

        Falling back to "first client in the dict" was wrong: a stale entry from
        a closed tab would win, and every reply was spoken into a dead socket
        while the actual user heard nothing.
        """
        self.prune()
        for ws, role in self._clients.items():
            if role == "tv" and self._alive(ws):
                return ws
        if requester is not None and self._alive(requester):
            return requester
        return next((w for w in self._clients if self._alive(w)), None)

    async def broadcast(self, message: dict[str, Any], exclude: WebSocket | None = None) -> None:
        for ws in list(self._clients):
            if ws is exclude:
                continue
            if not self._alive(ws):
                self.remove(ws)
                continue
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001
                self.remove(ws)

    @property
    def roles(self) -> list[str]:
        self.prune()
        return list(self._clients.values())


clients = ClientRegistry()


class AudioStreamer:
    """Synthesizes completed sentences and pushes them in order."""

    def __init__(self, ws: WebSocket, locale: str) -> None:
        self.ws = ws
        self.locale = locale
        self.buffer = SentenceBuffer()
        self.seq = 0
        self._tasks: list[asyncio.Task[None]] = []
        self._cancelled = False

    def cancel(self) -> None:
        """Stop synthesizing — the user interrupted."""
        self._cancelled = True
        for t in self._tasks:
            t.cancel()

    async def _send(self, seq: int, sentence: str) -> None:
        if self._cancelled:
            return
        # The voice follows the language of the reply, not of the question —
        # "answer me in Italian" produces Italian, and an English voice reading
        # it applies the wrong phonemes.
        spoken_locale = detect_language(sentence, ALLOWED_SPEECH_LANGS, self.locale)
        if spoken_locale != self.locale:
            self.locale = spoken_locale
        mp3 = await get_tts().synth_mp3(sentence, spoken_locale)
        if not mp3 or self._cancelled:
            return
        try:
            await self.ws.send_json(
                {
                    "type": "audio",
                    "seq": seq,
                    "mime": "audio/mpeg",
                    "text": sentence,
                    "b64": base64.b64encode(mp3).decode("ascii"),
                }
            )
        except Exception:  # noqa: BLE001
            pass  # client vanished mid-reply

    def _dispatch(self, sentences: list[str]) -> None:
        for s in sentences:
            seq = self.seq
            self.seq += 1
            # Fire-and-collect: synthesis of sentence N+1 overlaps playback of N.
            self._tasks.append(asyncio.create_task(self._send(seq, s)))

    def feed(self, delta: str) -> None:
        self._dispatch(self.buffer.feed(delta))

    async def finish(self) -> None:
        self._dispatch(self.buffer.flush())
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)



async def _say(ws, clients, wants_audio: bool, locale: str, message: str) -> None:
    """Answer without going near the model.

    Used when the decision has already been made — a refusal, or a question put
    to Ahmed about somebody else's request. Sending it through the orchestrator
    would mean paying for a turn to say a sentence we already have, and would
    give the model a chance to talk itself out of the refusal.
    """
    await clients.broadcast({"type": "text_delta", "text": message})
    if wants_audio:
        streamer = AudioStreamer(clients.audio_target(ws) or ws, locale)
        streamer.feed(message)
        await streamer.finish()
    await ws.send_json({"type": "final", "text": message,
                        "input_tokens": 0, "output_tokens": 0})


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    clients.add(ws, "console")
    orch: Orchestrator = _state["orchestrator"]
    confirm_cb = hub.confirm_callback(ws)
    wants_audio = False
    locale = "en"
    # Held in a dict so the barge_in branch can reach the streamer created by
    # the in-flight user_text turn.
    streamer_ref: dict[str, AudioStreamer | None] = {"s": None}
    # A request from somebody other than Ahmed, waiting on his yes or no.
    pending_request: dict[str, Any] = {}

    # Background results arrive unprompted, so they're pushed on the same
    # socket and spoken with the same voice as a normal reply.
    async def announce(payload: dict[str, Any]) -> None:
        await ws.send_json({"type": "task_done", **payload})
        # Only the designated speaker voices it, or every surface says the same
        # sentence at once.
        if wants_audio and clients.audio_target(ws) is ws and (speech := payload.get("speech")):
            streamer = AudioStreamer(ws, locale)
            streamer.feed(speech)
            await streamer.finish()

    watcher = get_watcher(orch.tasks_db)
    watcher.subscribe(announce)
    proactive = get_engine()
    proactive.subscribe(announce)

    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg: dict[str, Any] = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send_json({"type": "error", "text": "bad json"})
                continue

            mtype = msg.get("type")

            if mtype == "hello":
                wants_audio = bool(msg.get("wants_audio"))
                locale = msg.get("locale", locale)
                role = msg.get("role", "console")
                clients.set_role(ws, role)
                from ..persona import user_name

                await ws.send_json(
                    {
                        "type": "ready",
                        "audio": wants_audio and get_tts().available,
                        "user_name": user_name(orch.memory_db),
                        "role": role,
                        "surfaces": clients.roles,
                    }
                )
                await clients.broadcast({"type": "surfaces", "surfaces": clients.roles}, exclude=ws)

            elif mtype == "user_text":
                text = msg.get("text", "")
                locale = msg.get("locale", locale)

                # Who actually said this, when the microphone could tell. The
                # console and the phone do not know, and that is fine: an
                # unattributed request is treated as Ahmed's, because that is
                # who is holding the device.
                said_by = str(msg.get("said_by") or "").strip()
                from ..persona import user_name
                from ..safety.authority import Request, Verdict, judge, read_answer

                owner = (user_name(orch.memory_db) or "").strip()
                is_owner = not said_by or said_by.lower() == owner.lower()

                # Ahmed answering a question he was asked about somebody else.
                if is_owner and pending_request:
                    answer = read_answer(text)
                    if answer is not None:
                        held = pending_request.pop("request")
                        pending_request.clear()
                        if not answer:
                            await _say(ws, clients, wants_audio, locale,
                                       "Understood, I have left it.")
                            continue
                        text = held.text  # carry on with what they asked for

                elif not is_owner:
                    verdict, reason = judge(
                        Request(text=text, user_id=0, display_name=said_by, is_owner=False)
                    )
                    if verdict is Verdict.REFUSE:
                        await _say(ws, clients, wants_audio, locale, reason)
                        continue
                    if verdict is Verdict.ASK_OWNER:
                        pending_request["request"] = Request(
                            text=text, user_id=0, display_name=said_by, is_owner=False
                        )
                        await _say(
                            ws, clients, wants_audio, locale,
                            f"{said_by} asked me to {text.rstrip('.')}. "
                            "Ahmed, should I go ahead?",
                        )
                        continue
                # Audio is synthesized for whichever surface should speak, which
                # may not be the one that asked — you talk to your phone and the
                # TV answers.
                speaker = clients.audio_target(ws) or ws
                streamer = AudioStreamer(speaker, locale) if wants_audio else None
                streamer_ref["s"] = streamer

                # Mirror the question itself so other screens show what was asked.
                await clients.broadcast({"type": "user_said", "text": text}, exclude=ws)

                async def on_text(delta: str, _s=streamer) -> None:
                    await clients.broadcast({"type": "text_delta", "text": delta})
                    if _s:
                        _s.feed(delta)

                # Tool calls arrive as three separate events — start, arguments,
                # then result — so they are stitched back together here before
                # being written to the skills log as one reviewable record.
                pending: dict[str, dict] = {}

                async def on_activity(event: dict) -> None:
                    await clients.broadcast({"type": "activity", **event})
                    kind = event.get("kind")
                    tool_id = str(event.get("id") or "")

                    if kind == "tool_args" and tool_id:
                        pending[tool_id] = {
                            "tool": str(event.get("tool") or ""),
                            "args": event.get("args") or {},
                            "purpose": event.get("purpose") or "",
                            "started": time.perf_counter(),
                        }
                        return

                    if kind == "tool_result" and tool_id:
                        info = pending.pop(tool_id, {})
                        raw = str(event.get("tool") or info.get("tool") or "")
                        bare = raw.replace("mcp__", "")
                        server, _, tool = bare.partition("__")
                        elapsed = int((time.perf_counter() - info["started"]) * 1000) if info.get("started") else 0
                        args = dict(info.get("args") or {})
                        if purpose := info.get("purpose"):
                            args["_asked"] = purpose
                        skills_record(
                            server or "jarvis",
                            tool or bare,
                            args,
                            result=str(event.get("content") or ""),
                            is_error=bool(event.get("is_error")),
                            elapsed_ms=elapsed,
                            source="jarvis",
                        )

                try:
                    result = await orch.handle(
                        text,
                        on_text=on_text,
                        on_confirm=confirm_cb,
                        on_activity=on_activity,
                        locale=locale,
                    )
                except Exception as exc:  # noqa: BLE001
                    log.error("ws.turn_failed", error=str(exc))
                    await ws.send_json({"type": "error", "text": str(exc)[:300]})
                    continue

                if streamer:
                    await streamer.finish()

                await clients.broadcast(
                    {"type": "final", "text": result.text, "mirrored": True}, exclude=ws
                )
                await ws.send_json(
                    {
                        "type": "final",
                        "text": result.text,
                        "cost_usd": result.cost_usd,
                        "input_tokens": result.input_tokens,
                        "output_tokens": result.output_tokens,
                        "stop_reason": result.stop_reason,
                        "turn_id": result.turn_id,
                    }
                )

            elif mtype == "barge_in":
                # User started talking over Jarvis; drop anything still queued.
                if streamer_ref.get("s"):
                    streamer_ref["s"].cancel()

            elif mtype == "confirmation_response":
                hub.resolve(msg.get("id", ""), msg.get("decision", "deny"))

            elif mtype == "ping":
                await ws.send_json({"type": "pong"})

            else:
                await ws.send_json({"type": "error", "text": f"unknown type: {mtype}"})

    except WebSocketDisconnect:
        return
    finally:
        watcher.unsubscribe(announce)
        proactive.unsubscribe(announce)
        clients.remove(ws)
        await clients.broadcast({"type": "surfaces", "surfaces": clients.roles})
