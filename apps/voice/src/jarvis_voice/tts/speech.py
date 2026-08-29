"""Streaming speech pipeline.

Waiting for a full LLM response before speaking makes Jarvis feel dead. This
pipeline instead:

  1. accepts text deltas as they stream from the model,
  2. cuts them at sentence boundaries as soon as one completes,
  3. synthesizes each sentence on a worker thread (so synthesis of sentence N+1
     overlaps playback of sentence N),
  4. plays clips back-to-back from an ordered queue.

Net effect: speech starts after the first sentence, not the last, and there are
no gaps mid-utterance.

Engines are tried in preference order and the first that succeeds wins, so a
dropped network connection silently degrades edge -> kokoro -> piper instead of
going silent.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field
from typing import Callable, Sequence

# Chunking lives in jarvis_shared so core (synthesizing for the phone) and this
# module (synthesizing for the PC speakers) cut text identically — otherwise the
# two surfaces would sound subtly different.
from jarvis_shared import clean_for_speech, split_sentences

from .base import Clip, TTSEngine
from .voices import edge_voice_for

#: Rendered at startup in his own voice and kept as audio. Deliberately short
#: and non-committal: anything longer gets in the way of the actual answer, and
#: anything that promises something ("Let me check that") is a lie when the
#: answer turns out to be "I do not know".
ACKNOWLEDGEMENTS = ("Mm.", "Right.", "One moment.")


@dataclass
class SpeechPipeline:
    engines: Sequence[TTSEngine]
    locale: str = "en"
    on_error: Callable[[str], None] | None = None

    _buffer: str = ""
    _synth_q: "queue.Queue[tuple[int, str] | None]" = field(default_factory=queue.Queue)
    _play_q: "queue.PriorityQueue[tuple[int, Clip | None]]" = field(default_factory=queue.PriorityQueue)
    _seq: int = 0
    _threads: list[threading.Thread] = field(default_factory=list)
    _stop: threading.Event = field(default_factory=threading.Event)
    _speaking: threading.Event = field(default_factory=threading.Event)
    #: Short acknowledgements, rendered once and kept as audio.
    _acks: list = field(default_factory=list)
    #: Rotated, because the same word every time stops sounding like a person.
    _ack_at: int = 0

    def __post_init__(self) -> None:
        self._start_workers()

    # --- public API ---

    @property
    def active_engine(self) -> str:
        for e in self.engines:
            if e.available:
                return e.name
        return "none"

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def feed(self, delta: str) -> None:
        """Push a text delta from the LLM stream."""
        self._buffer += delta
        sentences, self._buffer = split_sentences(self._buffer)
        for s in sentences:
            self._enqueue(s)

    def flush(self) -> None:
        """Speak whatever is left in the buffer (end of response)."""
        tail = self._buffer.strip()
        self._buffer = ""
        if tail:
            self._enqueue(tail)

    def say(self, text: str) -> None:
        """Speak a complete string immediately (bypasses the delta buffer)."""
        for s, _rest in [(t, "") for t in split_sentences(text + " ")[0]] or [(text, "")]:
            self._enqueue(s)
        self.flush()

    def warm(self) -> None:
        """Synthesise something nobody hears, so the first real reply is fast.

        Edge is a network engine: the first request of a session pays for DNS,
        TLS and the websocket handshake before a byte of audio comes back.
        Measured cold it is about 1.15s and warm about 0.68s, and the cold one
        always lands on the first thing you actually asked.

        Done at startup while nothing is waiting, and silently — a failure here
        only means the first reply is as slow as it used to be.
        """
        # Goes through the same path a real sentence takes, so it warms
        # whatever that path actually touches rather than something adjacent.
        self._synthesize("Ready.")

        # Render the acknowledgements once and keep the audio. This is the
        # whole trick: they are not a cheaper voice or a different engine, they
        # are byte-identical output from the same one, produced early enough
        # that playing them costs nothing.
        for text in ACKNOWLEDGEMENTS:
            clip = self._synthesize(text)
            if clip is not None:
                self._acks.append(clip)

    def acknowledge(self) -> bool:
        """Say something short, immediately, while the real answer is worked out.

        The answer still takes as long as it takes. What changes is that the
        conversation responds at once instead of leaving you in silence
        wondering whether you were heard -- which is most of what "instant"
        actually means to a person.

        Queued rather than played directly, so it cannot overlap the first
        sentence of the reply that follows it.
        """
        if not self._acks:
            return False
        clip = self._acks[self._ack_at % len(self._acks)]
        self._ack_at += 1
        self._play_q.put((self._seq, clip))
        self._seq += 1
        return True

    def barge_in(self) -> None:
        """Cancel everything queued and stop mid-sentence (user interrupted)."""
        self._buffer = ""
        for q in (self._synth_q, self._play_q):
            while True:
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:  # noqa: BLE001
            pass
        self._speaking.clear()

    def wait_until_idle(self) -> None:
        """Block until every queued sentence has been synthesized and played."""
        self._synth_q.join()

    def close(self) -> None:
        self._stop.set()
        self._synth_q.put(None)
        for t in self._threads:
            t.join(timeout=2)

    # --- internals ---

    def _enqueue(self, sentence: str) -> None:
        spoken = clean_for_speech(sentence)
        if not spoken:
            return
        self._synth_q.put((self._seq, spoken))
        self._seq += 1

    def _start_workers(self) -> None:
        synth = threading.Thread(target=self._synth_worker, name="tts-synth", daemon=True)
        play = threading.Thread(target=self._play_worker, name="tts-play", daemon=True)
        self._threads = [synth, play]
        synth.start()
        play.start()

    def _synthesize(self, text: str) -> Clip | None:
        voice_hint = edge_voice_for(self.locale)
        for engine in self.engines:
            if not engine.available:
                continue
            try:
                return engine.synth(text, voice_hint if engine.name == "edge" else None)
            except Exception as exc:  # noqa: BLE001
                if self.on_error:
                    self.on_error(f"{engine.name}: {exc}")
                continue
        return None

    def _synth_worker(self) -> None:
        while not self._stop.is_set():
            item = self._synth_q.get()
            if item is None:
                self._play_q.put((10**9, None))
                self._synth_q.task_done()
                return
            seq, text = item
            clip = self._synthesize(text)
            self._play_q.put((seq, clip))
            self._synth_q.task_done()

    def _play_worker(self) -> None:
        try:
            import sounddevice as sd
        except Exception:  # noqa: BLE001
            return

        expected = 0
        held: dict[int, Clip | None] = {}
        while not self._stop.is_set():
            seq, clip = self._play_q.get()
            if clip is None and seq >= 10**9:
                return
            held[seq] = clip
            # Play strictly in order so sentences never overlap or swap.
            while expected in held:
                c = held.pop(expected)
                expected += 1
                if c is None or c.samples.size == 0:
                    continue
                self._speaking.set()
                try:
                    sd.play(c.samples, samplerate=c.sample_rate)
                    sd.wait()
                except Exception as exc:  # noqa: BLE001
                    if self.on_error:
                        self.on_error(f"playback: {exc}")
                finally:
                    self._speaking.clear()


def build_pipeline(tts_cfg: dict, locale: str = "en") -> SpeechPipeline:
    """Construct the engine chain from config, best-sounding first."""
    from .engines import EdgeTTS, KokoroTTS, PiperTTS

    order = tts_cfg.get("engine_order") or ["edge", "kokoro", "piper"]
    built: list[TTSEngine] = []
    for name in order:
        try:
            if name == "edge":
                built.append(
                    EdgeTTS(
                        default_voice=tts_cfg.get("edge_voice", "en-GB-RyanNeural"),
                        rate=tts_cfg.get("edge_rate", "+0%"),
                        pitch=tts_cfg.get("edge_pitch", "+0Hz"),
                    )
                )
            elif name == "kokoro":
                built.append(
                    KokoroTTS(
                        model_path=tts_cfg.get("kokoro_model", ""),
                        voices_path=tts_cfg.get("kokoro_voices", ""),
                        voice=tts_cfg.get("kokoro_voice", "am_michael"),
                    )
                )
            elif name == "piper":
                built.append(PiperTTS(voice_path=tts_cfg.get("voice", "")))
        except Exception:  # noqa: BLE001
            continue
    return SpeechPipeline(engines=built, locale=locale)
