"""Tests for getting Jarvis's voice into a Discord call.

Jarvis cannot hear a voice channel. Discord's end-to-end encryption closed
that door and no amount of care here reopens it — the record of what was tried
is in `decline_dave`. What he can do is be present in the call: everything he
says anywhere else arrives there, so the people sitting in it hear the
reminder, the briefing, and the answer to a question asked at the PC.

The failure mode being guarded against is a relay that quietly stops. It
shares no code path with anything a person exercises by hand, so a silent
death looks exactly like a quiet evening.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from jarvis_voice.ipc import CoreClient


class FakeSocket:
    """A websocket that replays a script and then closes."""

    def __init__(self, incoming: list[dict]):
        self.incoming = incoming
        self.sent: list[dict] = []

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    def __aiter__(self):
        async def gen():
            for message in self.incoming:
                yield json.dumps(message)
        return gen()

    async def close(self) -> None:
        pass


def drain(client: CoreClient, **kwargs) -> list[dict]:
    async def run():
        return [m async for m in client.listen(**kwargs)]
    return asyncio.run(run())


def test_listening_announces_itself_first():
    # Core only starts pushing to a socket that has said hello.
    client = CoreClient()
    client._ws = socket = FakeSocket([])
    drain(client)
    assert socket.sent and socket.sent[0]["type"] == "hello"


def test_a_relay_asks_for_words_not_audio():
    # It synthesises its own speech for Discord, so a streamed audio reply
    # would be a second copy that has to be thrown away.
    client = CoreClient()
    client._ws = socket = FakeSocket([])
    drain(client)
    assert socket.sent[0]["wants_audio"] is False


def test_unprompted_announcements_are_yielded():
    client = CoreClient()
    client._ws = FakeSocket([
        {"type": "task_done", "kind": "routine", "speech": "Good morning, Ahmed."},
        {"type": "task_done", "kind": "reminder", "speech": "Call the dentist."},
    ])
    got = drain(client)
    assert [m["speech"] for m in got] == ["Good morning, Ahmed.", "Call the dentist."]


def test_listening_does_not_stop_at_a_final_message():
    """The reason this method exists at all.

    `send_user` returns as soon as it sees "final", so a surface using it for
    announcements would go deaf after the first reply it happened to overhear.
    """
    client = CoreClient()
    client._ws = FakeSocket([
        {"type": "final", "text": "some earlier answer"},
        {"type": "task_done", "speech": "the briefing nobody would have heard"},
    ])
    got = drain(client)
    assert any(m.get("speech") == "the briefing nobody would have heard" for m in got)


def test_malformed_json_does_not_kill_the_connection():
    class Broken(FakeSocket):
        def __aiter__(self):
            async def gen():
                yield "{not json"
                yield json.dumps({"type": "task_done", "speech": "still here"})
            return gen()

    client = CoreClient()
    client._ws = Broken([])
    got = drain(client)
    assert [m["speech"] for m in got] == ["still here"]


def test_the_bot_exposes_the_relay_and_a_way_to_speak_without_a_guild():
    # An announcement has no channel attached — a reminder does not come from
    # a guild — so speaking it has to find the live connection instead.
    from jarvis_discord import bot as B

    assert hasattr(B.Jarvis, "relay_announcements")
    assert hasattr(B.Jarvis, "say_anywhere")


def test_hearing_is_still_honestly_reported_as_unavailable():
    # If py-cord ever ships DAVE support this flips, and the join message that
    # tells people to use /ask should stop being printed.
    from jarvis_discord.bot import decline_dave

    assert decline_dave() is False, (
        "voice reception is claimed to work; check py-cord issue 3139 before "
        "trusting it, and update the /join message either way"
    )
