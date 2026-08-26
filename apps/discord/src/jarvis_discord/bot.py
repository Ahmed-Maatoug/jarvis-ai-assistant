"""Jarvis on Discord: the voice channel, and the channel people type in.

A separate process, like apps/voice, because a gateway connection has to be
held open and an MCP server is request-and-response. One connection serves both
surfaces — text in #talk-to-jarvis and speech in a voice channel — since both
need the same websocket.

Joining is by invitation, not by watching: Jarvis follows Ahmed into a voice
channel when asked, and leaves when the channel empties. A bot that silently
joins whatever call you are in and starts transcribing is a different thing
than an assistant, and not the thing that was asked for.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import os

import discord

from jarvis_core.voice.stt import get_stt
from jarvis_core.voice.tts import get_tts
from jarvis_voice.ipc import CoreClient

from .listen import Utterances, pump, to_wav

log = logging.getLogger("jarvis.discord")

TALK_CHANNEL = "talk-to-jarvis"

#: Phrases that mean "come here" in the text channel.
JOIN_WORDS = ("join", "come here", "voice", "join voice", "get in here")
LEAVE_WORDS = ("leave", "go away", "disconnect", "leave voice")


def _slug(name: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class Jarvis(discord.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.voice_states = True
        super().__init__(intents=intents)

        self.core_url = os.environ.get("JARVIS_WS_URL") or "ws://127.0.0.1:8765/ws"
        self.owner_id = int(os.environ.get("DISCORD_OWNER_ID") or 0)
        self._stop = asyncio.Event()
        self._pump: asyncio.Task | None = None
        self._speaking = asyncio.Lock()

    # ------------------------------------------------------------- lifecycle

    async def on_ready(self) -> None:
        log.info("connected as %s", self.user)

    # ---------------------------------------------------------------- text

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.content.strip():
            return
        if _slug(getattr(message.channel, "name", "")) != TALK_CHANNEL:
            return

        said = message.content.strip()
        lowered = said.lower()

        if any(lowered.startswith(w) for w in LEAVE_WORDS):
            await self.leave_voice(message.guild)
            await message.channel.send("Leaving the voice channel.")
            return

        if any(lowered.startswith(w) for w in JOIN_WORDS):
            await self.join_caller(message)
            return

        async with message.channel.typing():
            reply = await self.ask_core(said)
        await message.channel.send(reply[:1900] or "(no reply)")

    # --------------------------------------------------------------- voice

    async def join_caller(self, message: discord.Message) -> None:
        """Follow whoever asked into the channel they are sitting in."""
        state = getattr(message.author, "voice", None)
        if state is None or state.channel is None:
            await message.channel.send(
                "You are not in a voice channel — join one and ask me again."
            )
            return

        await self.leave_voice(message.guild)
        voice = await state.channel.connect(timeout=45)
        await message.channel.send(f"Listening in **{state.channel.name}**. Just talk.")

        sink = Utterances()
        self._stop = asyncio.Event()
        voice.start_listening(sink)
        self._pump = asyncio.create_task(
            pump(sink, lambda uid, pcm: self.on_utterance(voice, uid, pcm), self._stop)
        )

    async def leave_voice(self, guild: discord.Guild | None) -> None:
        self._stop.set()
        if self._pump:
            self._pump.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._pump
            self._pump = None
        if guild and guild.voice_client:
            with contextlib.suppress(Exception):
                guild.voice_client.stop_listening()
            await guild.voice_client.disconnect(force=True)

    async def on_voice_state_update(self, member, before, after) -> None:
        """Leave once the humans have gone, rather than sitting in an empty room."""
        client = member.guild.voice_client
        if client is None or client.channel is None:
            return
        humans = [m for m in client.channel.members if not m.bot]
        if not humans:
            await self.leave_voice(member.guild)

    async def on_utterance(self, voice, user_id: int, pcm: bytes) -> None:
        try:
            said, _ = await get_stt().transcribe(to_wav(pcm), suffix=".wav")
        except Exception:  # noqa: BLE001
            log.exception("transcription failed")
            return

        said = said.strip()
        if not said:
            return
        log.info("heard %s: %s", user_id, said)

        reply = await self.ask_core(said)
        if reply:
            await self.say(voice, reply)

    # ---------------------------------------------------------------- core

    async def ask_core(self, said: str) -> str:
        """One turn through the orchestrator, over the same socket the PWA uses."""
        client = CoreClient(self.core_url)
        try:
            await client.connect()
        except OSError:
            return "I cannot reach my own core — is it running?"

        parts: list[str] = []
        try:
            async for msg in client.send_user(said):
                if msg.get("type") == "text_delta":
                    parts.append(msg.get("text", ""))
                elif msg.get("type") == "final" and not parts:
                    parts.append(msg.get("text", ""))
        finally:
            await client.close()
        return "".join(parts).strip()

    async def say(self, voice, text: str) -> None:
        """Speak into the channel, one utterance at a time.

        Serialised: two overlapping replies in a voice channel are unintelligible,
        and Discord only has one audio stream per connection anyway.
        """
        mp3 = await get_tts().synth_mp3(text)
        if not mp3 or not voice.is_connected():
            return

        async with self._speaking:
            done = asyncio.Event()
            source = discord.FFmpegPCMAudio(io.BytesIO(mp3), pipe=True)
            voice.play(source, after=lambda _: self.loop.call_soon_threadsafe(done.set))
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(done.wait(), timeout=120)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    from jarvis_core.settings import load

    load()  # puts .env where this process can see it
    token = (os.environ.get("DISCORD_TOKEN") or "").strip()
    if not token:
        raise SystemExit("DISCORD_TOKEN is not set — nothing to connect with.")
    Jarvis().run(token)


if __name__ == "__main__":
    main()
