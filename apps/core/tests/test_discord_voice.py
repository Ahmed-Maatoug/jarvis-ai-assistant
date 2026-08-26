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
