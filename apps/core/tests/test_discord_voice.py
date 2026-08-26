"""Tests for turning a Discord voice stream into utterances.

The segmentation is the part that decides whether talking to Jarvis feels like
a conversation or like shouting at a kiosk. Discord stops sending packets when
someone stops talking, so silence is the signal — these pin that the boundary
lands where a person would put it, and that the noise between sentences does
not become a Whisper pass.
"""

from __future__ import annotations

import asyncio
import io
import wave

import pytest
from jarvis_discord.listen import (
    CHANNELS,
    MIN_SPEECH_SECONDS,
    RATE,
    SAMPLE_WIDTH,
    Utterances,
    pump,
    seconds_of,
    to_wav,
)


def speech(seconds: float) -> bytes:
    return b"\x01\x00" * int(RATE * CHANNELS * seconds)


# ------------------------------------------------------------ segmentation


def test_audio_is_kept_while_someone_is_still_talking():
    sink = Utterances(silence=0.05)
    sink.write(speech(0.5), 7)
    # No pause yet, so nothing is finished.
    assert sink.take_finished() == []


def test_a_pause_ends_the_utterance():
    sink = Utterances(silence=0.01)
    sink.write(speech(0.5), 7)
    import time

    time.sleep(0.02)
    finished = sink.take_finished()
    assert len(finished) == 1
    user, pcm = finished[0]
    assert user == 7
    assert seconds_of(pcm) == pytest.approx(0.5, abs=0.01)


def test_an_utterance_is_only_reported_once():
    sink = Utterances(silence=0.01)
    sink.write(speech(0.5), 7)
    import time

    time.sleep(0.02)
    assert sink.take_finished()
    assert sink.take_finished() == []


def test_two_people_are_kept_apart():
    # Their packets interleave on the wire; the transcripts must not.
    sink = Utterances(silence=0.01)
    sink.write(b"\x01\x00" * 1000, 1)
    sink.write(b"\x02\x00" * 2000, 2)
    sink.write(b"\x01\x00" * 1000, 1)
    import time

    time.sleep(0.02)
    got = dict(sink.take_finished())
    assert len(got[1]) == 4000
    assert len(got[2]) == 4000


def test_speaking_again_starts_a_fresh_utterance():
    sink = Utterances(silence=0.01)
    sink.write(speech(0.4), 7)
    import time

    time.sleep(0.02)
    sink.take_finished()
    sink.write(speech(0.6), 7)
    time.sleep(0.02)
    _, pcm = sink.take_finished()[0]
    assert seconds_of(pcm) == pytest.approx(0.6, abs=0.01)


def test_empty_packets_are_ignored():
    sink = Utterances(silence=0.01)
    sink.write(b"", 7)
    import time

    time.sleep(0.02)
    assert sink.take_finished() == []


# ------------------------------------------------------------------- pump


@pytest.mark.asyncio
async def test_a_real_utterance_reaches_the_handler():
    sink = Utterances(silence=0.01)
    heard: list[tuple[int, float]] = []

    async def handle(user_id, pcm):
        heard.append((user_id, seconds_of(pcm)))

    stop = asyncio.Event()
    task = asyncio.create_task(pump(sink, handle, stop, interval=0.01))
    sink.write(speech(1.0), 7)
    await asyncio.sleep(0.15)
    stop.set()
    await task

    assert len(heard) == 1
    assert heard[0][0] == 7


@pytest.mark.asyncio
async def test_a_cough_is_not_transcribed():
    # Chair scrapes and breath arrive as tiny bursts. Each one costs a Whisper
    # pass and usually comes back as an invented word.
    sink = Utterances(silence=0.01)
    heard = []

    async def handle(user_id, pcm):
        heard.append(user_id)

    stop = asyncio.Event()
    task = asyncio.create_task(pump(sink, handle, stop, interval=0.01))
    sink.write(speech(MIN_SPEECH_SECONDS / 2), 7)
    await asyncio.sleep(0.15)
    stop.set()
    await task

    assert heard == []


@pytest.mark.asyncio
async def test_a_slow_handler_does_not_block_the_next_speaker():
    sink = Utterances(silence=0.01)
    started: list[int] = []

    async def handle(user_id, pcm):
        started.append(user_id)
        await asyncio.sleep(5)

    stop = asyncio.Event()
    task = asyncio.create_task(pump(sink, handle, stop, interval=0.01))
    sink.write(speech(1.0), 1)
    await asyncio.sleep(0.1)
    sink.write(speech(1.0), 2)
    await asyncio.sleep(0.1)
    stop.set()
    await task

    assert set(started) == {1, 2}


# -------------------------------------------------------------------- wav


def test_the_wav_describes_what_discord_actually_sends():
    # Core resamples with ffmpeg, so the header has to be honest or every
    # transcript comes out at the wrong speed.
    data = to_wav(speech(0.25))
    with wave.open(io.BytesIO(data)) as w:
        assert w.getframerate() == RATE
        assert w.getnchannels() == CHANNELS
        assert w.getsampwidth() == SAMPLE_WIDTH
        assert w.getnframes() == int(RATE * 0.25)


def test_duration_is_measured_from_the_byte_count():
    assert seconds_of(speech(2.0)) == pytest.approx(2.0)
    assert seconds_of(b"") == 0.0


# ----------------------------------------------- what py-cord actually sends

# The first version of write() assumed raw bytes and an integer id, because
# that is what the older sink API passed and what these tests fed it. py-cord
# 2.8 hands over a VoiceData carrying .pcm and a Member object. The tests
# agreed with the code and both were wrong, so these pin the real shape.


class FakeVoiceData:
    def __init__(self, pcm: bytes):
        self.pcm = pcm


class FakeMember:
    def __init__(self, ident: int):
        self.id = ident


def test_a_voicedata_object_is_understood():
    sink = Utterances(silence=0.01)
    sink.write(FakeVoiceData(speech(0.5)), FakeMember(7))
    import time

    time.sleep(0.02)
    finished = sink.take_finished()
    assert len(finished) == 1
    assert finished[0][0] == 7


def test_raw_bytes_and_an_int_still_work():
    sink = Utterances(silence=0.01)
    sink.write(speech(0.5), 7)
    import time

    time.sleep(0.02)
    assert len(sink.take_finished()) == 1


def test_a_packet_with_no_speaker_is_dropped():
    # source is Optional on VoiceData; filing audio under None would merge
    # every unattributed packet into one imaginary person.
    sink = Utterances(silence=0.01)
    sink.write(FakeVoiceData(speech(0.5)), None)
    import time

    time.sleep(0.02)
    assert sink.take_finished() == []


def test_an_empty_voicedata_is_dropped():
    sink = Utterances(silence=0.01)
    sink.write(FakeVoiceData(b""), FakeMember(7))
    import time

    time.sleep(0.02)
    assert sink.take_finished() == []


def test_the_sink_satisfies_pycords_event_router():
    # start_listening dies on an AttributeError without these, before any
    # audio moves at all.
    sink = Utterances()
    assert isinstance(sink.__sink_listeners__, list)
    assert list(sink.walk_children()) == []


def test_the_sink_asks_for_decoded_audio_not_opus():
    # Without is_opus the decoder dies on the first RTP packet — which is to
    # say, exactly when somebody starts talking. Whisper wants PCM anyway.
    assert Utterances().is_opus() is False


# ------------------------------------------------------------------ DAVE


def test_declining_dave_zeroes_the_advertised_version():
    """DAVE encrypts the Opus payload under the transport encryption.

    Packets decrypt and then decode to noise, because what is inside is still
    ciphertext only the participants can open. Declaring 0 is how a client says
    it cannot take part, and Discord downgrades the session.
    """
    import discord.voice.state as state
    from jarvis_discord.bot import decline_dave

    decline_dave()
    assert state.DAVE_PROTOCOL_VERSION == 0


def test_declining_twice_is_harmless():
    from jarvis_discord.bot import decline_dave

    decline_dave()
    # Already zero, so nothing left to patch.
    assert decline_dave() is False
