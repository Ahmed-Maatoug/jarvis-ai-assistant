"""Turning a Discord voice stream into utterances.

Discord hands over decoded PCM one packet at a time, per speaker, and simply
stops sending when someone stops talking. That silence is the segmentation
signal — no energy threshold or VAD model needed, because the client at the
other end already did that work before the audio ever left their machine.

The sink's write() runs on the decoder's own thread, so nothing here touches
the event loop directly. Audio is buffered under a lock and an async poller
picks up whatever has gone quiet.
"""

from __future__ import annotations

import asyncio
import io
import threading
import time
import wave
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from discord.sinks import Sink

#: Discord always decodes to this.
RATE = 48_000
CHANNELS = 2
SAMPLE_WIDTH = 2

#: How long a speaker must be quiet before we call it a finished sentence.
#: Short enough to feel like a conversation, long enough to survive the pause
#: in the middle of one.
SILENCE_SECONDS = 0.9

#: Below this an "utterance" is a cough, a chair, or the tail of someone else's
#: audio. Transcribing it wastes a Whisper pass and usually invents a word.
MIN_SPEECH_SECONDS = 0.35


def to_wav(pcm: bytes, rate: int = RATE, channels: int = CHANNELS) -> bytes:
    """Wrap raw PCM in a WAV container.

    Core's transcriber runs whatever it is given through ffmpeg, so handing it
    a real WAV means the resample to Whisper's 16kHz mono happens there rather
    than being reimplemented here badly.
    """
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(SAMPLE_WIDTH)
        out.setframerate(rate)
        out.writeframes(pcm)
    return buffer.getvalue()


def seconds_of(pcm: bytes) -> float:
    return len(pcm) / (RATE * CHANNELS * SAMPLE_WIDTH)


@dataclass
class Speaker:
    chunks: list[bytes] = field(default_factory=list)
    last_packet: float = 0.0

    @property
    def pcm(self) -> bytes:
        return b"".join(self.chunks)


class Utterances(Sink):
    """Collects speech per person and reports each finished utterance."""

    #: py-cord 2.8's event router registers speaking-state callbacks from this,
    #: and every Sink in the release is missing it — including the library's own
    #: — so start_listening dies on an AttributeError before any audio moves.
    #: Decoded audio does not come through here at all: the packet router calls
    #: write() directly. An empty list satisfies the router and costs nothing,
    #: because knowing exactly when someone started talking is not needed when
    #: the silence between packets already marks the boundary.
    __sink_listeners__: list[tuple[str, str]] = []

    def __init__(self, silence: float = SILENCE_SECONDS) -> None:
        super().__init__()
        self.silence = silence
        self._speakers: dict[int, Speaker] = {}
        self._lock = threading.Lock()

    def walk_children(self):
        """No child sinks. The router walks these to register their events."""
        return ()

    def is_opus(self) -> bool:
        """Whether to hand over raw Opus instead of decoded PCM.

        No: Whisper wants PCM, and the decoder py-cord builds for us is better
        than anything reimplemented here. Without this method the decoder dies
        the moment the first RTP packet arrives — which is to say, exactly when
        somebody starts talking.
        """
        return False

    # Called by the decoder thread, once per packet.
    def write(self, data, user) -> None:
        """Take one decoded packet.

        py-cord hands over a VoiceData carrying .pcm and a Member, not raw
        bytes and an id. Both shapes are accepted because the older sink API
        passed the latter, and a sink that only understands one of them fails
        at the point where audio would have arrived — silently, since this runs
        on the decoder thread where an exception goes to a log nobody reads.
        """
        pcm = getattr(data, "pcm", data)
        if not isinstance(pcm, (bytes, bytearray, memoryview)) or not pcm:
            return

        user_id = getattr(user, "id", user)
        if not isinstance(user_id, int):
            return

        with self._lock:
            speaker = self._speakers.setdefault(user_id, Speaker())
            speaker.chunks.append(bytes(pcm))
            speaker.last_packet = time.monotonic()

    def take_finished(self) -> list[tuple[int, bytes]]:
        """Whoever has gone quiet long enough, and what they said."""
        now = time.monotonic()
        ready: list[tuple[int, bytes]] = []
        with self._lock:
            for user_id, speaker in list(self._speakers.items()):
                if not speaker.chunks or now - speaker.last_packet < self.silence:
                    continue
                ready.append((user_id, speaker.pcm))
                del self._speakers[user_id]
        return ready


async def pump(
    sink: Utterances,
    handle: Callable[[int, bytes], Awaitable[None]],
    stop: asyncio.Event,
    interval: float = 0.2,
) -> None:
    """Watch for finished utterances and hand them on.

    Each one is handled in its own task so a slow transcription does not stall
    the next person speaking.
    """
    pending: set[asyncio.Task] = set()
    try:
        while not stop.is_set():
            for user_id, pcm in sink.take_finished():
                if seconds_of(pcm) < MIN_SPEECH_SECONDS:
                    continue
                task = asyncio.create_task(handle(user_id, pcm))
                pending.add(task)
                task.add_done_callback(pending.discard)
            await asyncio.sleep(interval)
    finally:
        for task in pending:
            task.cancel()
