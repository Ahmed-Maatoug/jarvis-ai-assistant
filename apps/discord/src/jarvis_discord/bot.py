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

import asyncio
import contextlib
import io
import importlib
import logging
import os

import discord

import httpx

from jarvis_voice.ipc import CoreClient

from .authority import Request, Verdict, approval_prompt, judge, read_answer
from .listen import Utterances, pump, to_wav

log = logging.getLogger("jarvis.discord")


def decline_dave() -> bool:
    """Left in place, deliberately doing nothing.

    DAVE encrypts the Opus payload underneath the transport encryption, so
    packets decrypt cleanly and then decode to noise. Declaring protocol
    version 0 is the documented way for a client to say it cannot take part —
    but Discord refuses the connection when it sees a zero, closing the voice
    websocket with 4017 and sending the bot into a join-fail-retry loop that
    looks, from the outside, like it is crashing.

    So DAVE is not optional, py-cord cannot decrypt it, and there is no third
    option. Voice reception stays unavailable until py-cord ships DAVE support
    (their issue 3139). This stays as the record of what was tried, so nobody
    spends another evening rediscovering 4017.
    """
    return False


class Jarvis(discord.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.voice_states = True
        # Reading what people type is a privileged intent that has to be turned
        # on in the developer portal, and asking for it when it is not enabled
        # fails the connection outright rather than degrading. Slash commands
        # need no such permission, so they drive everything and plain-text chat
        # is the part that is opt-in.
        self.reads_text = (os.environ.get("DISCORD_MESSAGE_CONTENT") or "").strip() in ("1", "true", "yes")
        intents.message_content = self.reads_text

        # Commands registered globally can take an hour to show up in the
        # client; registered against a guild they appear immediately. There is
        # only one server here, so waiting an hour to try /join is pure cost.
        guild = (os.environ.get("DISCORD_GUILD_ID") or "").strip()
        super().__init__(intents=intents, debug_guilds=[int(guild)] if guild.isdigit() else None)

        self.core_url = os.environ.get("JARVIS_WS_URL") or "ws://127.0.0.1:8765/ws"
        # Speech goes through core over HTTP rather than being done here. Core
        # already holds the models; a second copy of large-v3 on a 6GB card is
        # an out-of-memory risk, and loading it blocks this process's event
        # loop long enough for Discord to abandon the interaction.
        self.http_url = self.core_url.replace("ws://", "http://").replace("wss://", "https://").removesuffix("/ws")
        self.owner_id = int(os.environ.get("DISCORD_OWNER_ID") or 0)
        self._stop = asyncio.Event()
        self._pump: asyncio.Task | None = None
        self._relay: asyncio.Task | None = None
        self._speaking = asyncio.Lock()
        self.can_hear = False
        #: Requests from other people waiting on Ahmed's yes or no.
        self._pending: dict[int, tuple[Request, object]] = {}
        self._add_commands()

    # ------------------------------------------------------------- lifecycle

    async def on_ready(self) -> None:
        log.info("connected as %s", self.user)
        # Started here rather than in __init__: there is no running loop until
        # the gateway is up, and a task created before it has nowhere to run.
        if self._relay is None or self._relay.done():
            self._relay = asyncio.create_task(self.relay_announcements())
        if not self.reads_text:
            log.info(
                "plain-text chat is off. Use /join, /leave and /ask. To type "
                "normally instead, enable Message Content Intent in the Discord "
                "developer portal and set DISCORD_MESSAGE_CONTENT=1 in .env."
            )

    # ---------------------------------------------------------------- text

    async def on_message(self, message: discord.Message) -> None:
        """Handle a typed message.

        Discord withholds message content without the privileged intent, with
        one exception: a message that mentions the bot arrives complete. So
        "@JARVIS join" works with no portal toggle and no waiting for commands
        to propagate, which makes it the reliable way in.
        """
        if message.author.bot or not message.content.strip():
            return

        mentioned = self.user in getattr(message, "mentions", [])
        if not mentioned and _slug(getattr(message.channel, "name", "")) != TALK_CHANNEL:
            return

        said = message.content
        if mentioned:
            said = said.replace(f"<@{self.user.id}>", "").replace(f"<@!{self.user.id}>", "")
        said = said.strip()
        if not said:
            await message.channel.send("Yes? Try `@JARVIS join`, or ask me something.")
            return
        lowered = said.lower()

        if any(lowered.startswith(w) for w in LEAVE_WORDS):
            await self.leave_voice(message.guild)
            await message.channel.send("Leaving the voice channel.")
            return

        if any(lowered.startswith(w) for w in JOIN_WORDS):
            await self.join_caller(message)
            return

        request = Request(
            text=said,
            user_id=message.author.id,
            display_name=getattr(message.author, "display_name", ""),
            is_owner=message.author.id == self.owner_id,
        )
        if request.is_owner and self._pending:
            answer = read_answer(said)
            if answer is not None:
                await self.settle(None, answer)
                await message.channel.send("Done." if answer else "Left it alone.")
                return

        verdict, reason = judge(request)
        if verdict is Verdict.REFUSE:
            await message.channel.send(reason)
            return
        if verdict is Verdict.ASK_OWNER:
            await self.hold(request, reason)
            await message.channel.send(reason)
            return

        async with message.channel.typing():
            reply = await self.ask_core(said)
        await message.channel.send(reply[:1900] or "(no reply)")
        await self.say_in(message.guild, reply)

    # ------------------------------------------------------------- commands

    def _add_commands(self) -> None:
        """Slash commands, which work without any privileged intent.

        This is the whole reason they exist here: reading what someone typed
        needs a portal toggle, but an explicit command carries its own payload.
        """

        @self.slash_command(name="join", description="Have Jarvis join your voice channel")
        async def join(ctx: discord.ApplicationContext) -> None:
            # Defer first. Discord abandons an interaction after three seconds,
            # and everything below can take longer than that.
            await ctx.defer()
            state = getattr(ctx.author, "voice", None)
            if state is None or state.channel is None:
                await ctx.respond(
                    "You are not in a voice channel — join one and run this again."
                )
                return
            hearing = await self.enter(ctx.guild, state.channel)
            if hearing:
                await ctx.respond(f"Listening in **{state.channel.name}**. Just talk.")
            else:
                await ctx.respond(
                    f"In **{state.channel.name}** and I can speak here, but I cannot "
                    "hear yet — Discord's end-to-end encryption broke voice reception "
                    "for bots and the library has not caught up.\n"
                    "Use `/ask`, the wake word at the PC, or the console, and I will "
                    "answer out loud in this channel."
                )

        @self.slash_command(name="leave", description="Send Jarvis away")
        async def leave(ctx: discord.ApplicationContext) -> None:
            await self.leave_voice(ctx.guild)
            await ctx.respond("Left the voice channel.")

        # This module deliberately has no `from __future__ import annotations`.
        # py-cord reads these annotations at runtime and calls issubclass() on
        # what it finds, so stringified annotations break every command that
        # takes an argument — including when the annotation is a discord.Option.
        @self.slash_command(name="ask", description="Ask Jarvis something")
        async def ask(
            ctx: discord.ApplicationContext,
            question: str = "",
        ) -> None:
            await ctx.defer()
            request = Request(
                text=question,
                user_id=ctx.author.id,
                display_name=getattr(ctx.author, "display_name", ""),
                is_owner=ctx.author.id == self.owner_id,
            )
            verdict, reason = judge(request)
            if verdict is Verdict.REFUSE:
                await ctx.respond(reason)
                return
            if verdict is Verdict.ASK_OWNER:
                await self.hold(request, reason)
                await ctx.respond(reason)
                return
            reply = await self.ask_core(question)
            await ctx.respond(reply[:1900] or "(no reply)")
            # If he is in a voice channel, say it out loud there too. Answering
            # in text while sitting in the call is the thing Ahmed did not want.
            await self.say_in(ctx.guild, reply)


    # --------------------------------------------------------------- voice

    async def join_caller(self, message: discord.Message) -> None:
        """Follow whoever asked into the channel they are sitting in."""
        state = getattr(message.author, "voice", None)
        if state is None or state.channel is None:
            await message.channel.send(
                "You are not in a voice channel — join one and ask me again."
            )
            return

        hearing = await self.enter(message.guild, state.channel)
        await message.channel.send(
            f"Listening in **{state.channel.name}**. Just talk."
            if hearing
            else f"In **{state.channel.name}**. I can speak but not hear — use `/ask`."
        )

    async def enter(self, guild, channel) -> bool:
        """Join a voice channel, and listen to it if Discord still allows that.

        Returns whether hearing actually started. Speaking works either way, so
        a failure to listen is not a failure to join — Jarvis sits in the
        channel and talks, and the words come from somewhere else.
        """
        await self.leave_voice(guild)
        voice = await channel.connect(timeout=45)
        self._stop = asyncio.Event()

        sink = Utterances()
        # py-cord's reader has the line that hands the sink its client
        # commented out (receive/reader.py:89), and the Opus decoder asserts on
        # it the instant a packet arrives — so listening dies the moment
        # somebody speaks. Set before start_listening, which starts the decoder
        # threads in its constructor.
        sink.vc = voice
        try:
            voice.start_listening(sink)
        except Exception as exc:  # noqa: BLE001
            # Voice reception is broken upstream pending DAVE support, and the
            # symptom is an AttributeError from deep inside the router rather
            # than anything catchable by type.
            log.warning("cannot listen in this channel: %s", exc)
            self.can_hear = False
            return False

        self.can_hear = True
        self._pump = asyncio.create_task(
            pump(sink, lambda uid, pcm: self.on_utterance(voice, uid, pcm), self._stop)
        )
        return True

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

    async def transcribe(self, pcm: bytes) -> str:
        """Ask core what was said."""
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{self.http_url}/api/stt",
                files={"audio": ("speech.wav", to_wav(pcm), "audio/wav")},
            )
            response.raise_for_status()
            return (response.json().get("text") or "").strip()

    async def on_utterance(self, voice, user_id: int, pcm: bytes) -> None:
        try:
            said = await self.transcribe(pcm)
        except Exception:  # noqa: BLE001
            log.exception("transcription failed")
            return

        said = said.strip()
        if not said:
            return
        log.info("heard %s: %s", user_id, said)

        member = voice.channel.guild.get_member(user_id) if voice.channel else None
        request = Request(
            text=said,
            user_id=user_id,
            display_name=getattr(member, "display_name", ""),
            is_owner=user_id == self.owner_id,
        )

        # Ahmed answering a question he was asked about somebody else.
        if request.is_owner and self._pending:
            answer = read_answer(said)
            if answer is not None:
                await self.settle(voice, answer)
                return

        verdict, reason = judge(request)
        if verdict is Verdict.REFUSE:
            await self.say(voice, reason)
            return
        if verdict is Verdict.ASK_OWNER:
            await self.hold(request, reason, voice)
            return

        reply = await self.ask_core(said)
        if reply:
            await self.say(voice, reply)

    # ----------------------------------------------------------- authority

    async def hold(self, request: Request, reason: str, voice=None) -> None:
        """Park somebody else's request and put it to Ahmed."""
        self._pending[request.user_id] = (request, voice)
        if voice is not None:
            await self.say(voice, reason)
        await self.tell_owner(approval_prompt(request, reason))

    async def settle(self, voice, approved: bool) -> None:
        """Carry out, or drop, whatever was waiting."""
        if not self._pending:
            return
        user_id, (request, held_voice) = next(iter(self._pending.items()))
        self._pending.clear()
        target = voice or held_voice

        if not approved:
            if target is not None:
                await self.say(target, "Ahmed said no, so I will leave that.")
            return

        reply = await self.ask_core(request.text)
        if reply and target is not None:
            await self.say(target, reply)

    async def tell_owner(self, text: str) -> None:
        """Reach Ahmed directly, wherever he is."""
        if not self.owner_id:
            log.warning("no DISCORD_OWNER_ID set, cannot ask for approval")
            return
        try:
            owner = self.get_user(self.owner_id) or await self.fetch_user(self.owner_id)
            await owner.send(text)
        except Exception:  # noqa: BLE001
            log.exception("could not reach the owner for approval")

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

    async def say_in(self, guild, text: str) -> None:
        """Speak into whatever voice channel he is currently sitting in."""
        client = getattr(guild, "voice_client", None)
        if client is not None and client.is_connected() and text:
            await self.say(client, text)

    async def say_anywhere(self, text: str) -> bool:
        """Speak into whichever voice channel Jarvis happens to be in.

        Announcements do not come from a guild — a reminder or a morning
        briefing has no channel attached — so the one live voice connection is
        found rather than looked up.
        """
        for guild in self.guilds:
            client = getattr(guild, "voice_client", None)
            if client is not None and client.is_connected():
                await self.say(client, text)
                return True
        return False

    async def relay_announcements(self) -> None:
        """Say things core decided to say, in the call.

        Jarvis cannot hear a voice channel — Discord's end-to-end encryption
        closed that door and no amount of care here reopens it. What he can do
        is be present in it: everything he says anywhere else now arrives in
        the call, so the people sitting in it hear the reminder, the briefing
        and the answer to the question somebody asked at the PC.

        A separate connection from `ask_core`, because that one stops reading
        at "final" and would swallow anything that arrived between requests.
        """
        while not self.is_closed():
            client = CoreClient(self.core_url)
            try:
                await client.connect()
                async for message in client.listen():
                    if message.get("type") != "task_done":
                        continue
                    speech = (message.get("speech") or "").strip()
                    if not speech:
                        continue
                    if await self.say_anywhere(speech):
                        log.info("relayed to voice: %s", speech[:80])
            except asyncio.CancelledError:
                await client.close()
                return
            except Exception as exc:  # noqa: BLE001
                # Core restarting is normal and not worth a stack trace every
                # time; the loop simply waits and reconnects.
                log.info("announcement relay reconnecting (%s)", str(exc)[:120])
            finally:
                with contextlib.suppress(Exception):
                    await client.close()
            await asyncio.sleep(5)

    async def say(self, voice, text: str) -> None:
        """Speak into the channel, one utterance at a time.

        Serialised: two overlapping replies in a voice channel are unintelligible,
        and Discord only has one audio stream per connection anyway.
        """
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{self.http_url}/api/tts", data={"text": text[:2000], "locale": "en"}
                )
                response.raise_for_status()
                mp3 = response.content
        except Exception:  # noqa: BLE001
            log.exception("speech synthesis failed")
            return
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
