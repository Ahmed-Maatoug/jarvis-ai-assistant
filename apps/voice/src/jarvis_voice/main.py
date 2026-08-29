"""jarvis-voice entrypoint.

Loop:
  1. Listen on the default mic for the wake word (openWakeWord).
  2. Record until silence (VAD).
  3. Transcribe with faster-whisper (language auto-detected).
  4. Stream the text to core over WebSocket, speaking each sentence as it
     arrives so Jarvis starts talking before the model finishes thinking.

Missing models degrade instead of crashing: no wake model means push-to-talk
still works, no TTS engine means text-only. That keeps first-run usable while
`scripts/install.ps1` is still downloading things.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import queue
import sys
from pathlib import Path

import numpy as np
import sounddevice as sd
import yaml

from .ipc import CoreClient
from .stt import CoreSTT
from .tts import build_pipeline
from .vad import SileroVAD
from .wake import WakeWordDetector

SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280  # 80ms @ 16k

#: How long to wait for somebody to actually start talking after the wake word.
#: Generous on purpose: saying "Hey Jarvis" and then drawing breath is the
#: normal way people speak, and the old code treated that pause as the end of
#: an utterance that had never begun.
LEAD_IN_MS = 3500

#: Consecutive loud speech frames before an interruption is believed. Five is
#: 400ms — long enough that a cough or a door does not cut Jarvis off, short
#: enough that talking over him feels immediate.
BARGE_FRAMES = 5

#: How loud a frame must be to count as somebody talking over him, out of
#: 32768. Below this it is assumed to be his own voice coming back through the
#: microphone, since there is no echo cancellation in the path.
BARGE_LEVEL = 2500


def _no_speech(chunks: list) -> str:
    """Why no speech was found, including how loud the room actually was.

    A microphone producing nothing and a microphone producing audio the
    detector will not call speech are different problems, and the level tells
    them apart at a glance rather than after an hour of guessing.
    """
    if not chunks:
        return "no audio captured at all — check the input device"
    peak = int(max(int(np.abs(c).max()) for c in chunks))
    if peak < 200:
        return f"silence on the microphone (peak {peak}/32768) — wrong input device, or muted"
    if peak < 1500:
        return f"audio too quiet to register as speech (peak {peak}/32768) — turn the mic up"
    return f"heard sound but not speech (peak {peak}/32768)"


def _load_cfg(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


class VoiceLoop:
    def __init__(self, cfg: dict, core_url: str) -> None:
        v = cfg["voice"]
        self.cfg = cfg
        self.wake = WakeWordDetector(v["wake_word"]["model_path"], v["wake_word"]["threshold"])
        self.vad = SileroVAD(SAMPLE_RATE, v["vad"]["min_silence_ms"])
        # Core owns the only Whisper model. Loading a second copy filled the
        # 6GB card and transcription stalled forever, which looked exactly like
        # a wake word that fired and then hung.
        self.stt = CoreSTT(core_url.replace("ws://", "http://").replace("wss://", "https://").removesuffix("/ws"))
        default_locale = cfg.get("i18n", {}).get("default_locale", "en")
        self.speech = build_pipeline(v["tts"], locale=default_locale)
        self.core = CoreClient(core_url)
        self._audio_q: queue.Queue[np.ndarray] = queue.Queue()
        #: The turn currently being answered, so it can be cancelled.
        self._turn: asyncio.Task | None = None
        self._barge = 0
        self.barge_level = int(v.get("barge_in_level", BARGE_LEVEL))

    def _audio_cb(self, indata, frames, time, status) -> None:  # noqa: ANN001
        if status:
            return
        self._audio_q.put((indata[:, 0] * 32768).clip(-32768, 32767).astype(np.int16).copy())

    def _record_utterance(self, max_seconds: int = 15) -> np.ndarray:
        """Record what was said after the wake word.

        Trailing silence only counts once speech has actually started. Without
        that distinction the pause between "Hey Jarvis" and the sentence itself
        *is* the trailing silence: recording stopped after about seven hundred
        milliseconds, handed a second of room tone to Whisper, and printed
        "nothing heard" — which looks exactly like a microphone that does not
        work, while the wake word that just fired proves it does.

        So there are two separate clocks. One waits for you to begin, and is
        generous because drawing breath is normal. The other decides you have
        finished, and is short because a long tail feels like lag.
        """
        chunks: list[np.ndarray] = []
        silent = 0
        started = False

        max_frames = int(max_seconds * SAMPLE_RATE / FRAME_SAMPLES)
        needed = max(1, int(self.vad.min_silence_ms * SAMPLE_RATE / 1000 / FRAME_SAMPLES))
        patience = max(1, int(LEAD_IN_MS * SAMPLE_RATE / 1000 / FRAME_SAMPLES))

        for _ in range(max_frames):
            frame = self._audio_q.get()
            chunks.append(frame)

            if self.vad.is_speech(frame):
                started = True
                silent = 0
                continue

            silent += 1
            if started:
                if silent >= needed:
                    break          # they stopped talking
            elif silent >= patience:
                # Woken by mistake, or nobody followed it up. Returning nothing
                # is honest; sending several seconds of room tone to Whisper
                # produces a confident transcription of a cough.
                self._last_reason = _no_speech(chunks)
                return np.zeros(0, dtype=np.int16)

        if not started:
            self._last_reason = _no_speech(chunks)
            return np.zeros(0, dtype=np.int16)
        self._last_reason = ""
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.int16)

    def _answering(self) -> bool:
        return self._turn is not None and not self._turn.done()

    def _interrupted(self, frame: np.ndarray) -> bool:
        """Whether somebody is talking over Jarvis.

        The hard part is not detecting speech, it is not detecting *his* speech.
        There is no echo cancellation here, so the loudspeaker feeds straight
        back into the microphone and a plain VAD check makes Jarvis interrupt
        himself after one syllable.

        Two things together are enough in practice: the frame has to be loud —
        louder than the bleed-through from the speakers usually is — and it has
        to stay that way for a few frames running. A cough clears one bar and a
        stray word clears the other; a person actually talking clears both.

        On speakers at high volume this will still trigger occasionally. That is
        why it is a threshold in the config rather than a constant here.
        """
        peak = int(np.abs(frame).max())
        if peak < self.barge_level or not self.vad.is_speech(frame):
            self._barge = 0
            return False
        self._barge += 1
        return self._barge >= BARGE_FRAMES

    async def _cut_off(self) -> None:
        """Stop talking and abandon the turn in flight.

        Both halves matter. Silencing the speaker while the model keeps
        streaming means the next sentence starts playing a moment later, which
        reads as Jarvis ignoring you and then arguing.
        """
        self._barge = 0
        self.speech.barge_in()
        turn, self._turn = self._turn, None
        if turn is not None and not turn.done():
            turn.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await turn

    def _respond(self, audio: np.ndarray) -> None:
        """Answer, as a task, so it can be interrupted while it runs."""
        if audio.size:
            # Answer the moment you stop talking, before anything has been
            # transcribed or thought about. The reply still takes as long as it
            # takes; the silence in front of it is what made it feel dead.
            self.speech.acknowledge()
        self._turn = asyncio.create_task(self._handle_utterance(audio))

    async def _handle_utterance(self, audio: np.ndarray) -> None:
        try:
            text, lang, said_by = await self.stt.transcribe_full(audio)
        except Exception as exc:  # noqa: BLE001
            # A failed transcription must not end the listener. Before this,
            # one bad utterance killed the process and honcho took the whole
            # stack down with it.
            print(f"[stt] failed: {exc}", flush=True)
            return
        if not text.strip():
            # Two very different failures used to print the same line. The
            # microphone being silent and Whisper returning nothing from real
            # audio need opposite fixes, and "nothing heard" fitted both.
            reason = getattr(self, "_last_reason", "")
            print(f"[you] ({reason or 'transcribed to nothing'})", flush=True)
            return
        print(f"[{said_by or 'you'}] ({lang}) {text}", flush=True)

        # Answer in the language the user spoke.
        self.speech.locale = lang

        await self.core.connect()
        try:
            spoken_any = False
            async for msg in self.core.send_user(text, locale=lang, said_by=said_by):
                mtype = msg.get("type")
                if mtype == "text_delta":
                    delta = msg.get("text", "")
                    self.speech.feed(delta)
                    spoken_any = True
                    print(delta, end="", flush=True)
                elif mtype == "confirmation_request":
                    req = msg.get("req", {})
                    self.speech.say(f"Confirm: {req.get('tool', 'an action')}. {req.get('reason', '')}")
                elif mtype == "final":
                    self.speech.flush()
                    if not spoken_any and (full := msg.get("text", "")):
                        self.speech.say(full)
                    print(flush=True)
        finally:
            await self.core.close()

    async def run(self) -> None:
        wake_status = "on" if self.wake.enabled else "OFF (run scripts/install.ps1 to fetch the model)"
        print(
            f"jarvis-voice ready.  wake={wake_status}  tts={self.speech.active_engine}",
            flush=True,
        )

        stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=FRAME_SAMPLES,
            callback=self._audio_cb,
        )
        # Warm the speech engine before anything is waiting on it. The first
        # synthesis of a session pays for the network handshake, and without
        # this it is always the first thing you asked for that pays it.
        await asyncio.to_thread(self.speech.warm)

        stream.start()
        try:
            while True:
                frame = await asyncio.to_thread(self._audio_q.get)
                if not self.wake.enabled:
                    await asyncio.sleep(0.5)
                    continue

                # While Jarvis is talking, listen for being interrupted rather
                # than ignoring the microphone. Skipping audio here is what made
                # it impossible to cut him off mid-sentence: the pipeline has
                # always been able to stop, but nothing was ever listening for
                # a reason to.
                if self.speech.is_speaking or self._answering():
                    if self._interrupted(frame):
                        print("[interrupted]", flush=True)
                        await self._cut_off()
                        audio = await asyncio.to_thread(self._record_utterance)
                        self._respond(audio)
                    continue

                self._barge = 0
                if self.wake.feed(frame):
                    print("[wake]", flush=True)
                    self.wake.reset()
                    audio = await asyncio.to_thread(self._record_utterance)
                    self._respond(audio)
        finally:
            await self._cut_off()
            stream.stop()
            stream.close()
            self.speech.close()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="config/jarvis.yaml")
    p.add_argument("--core-url", default="ws://127.0.0.1:8765/ws")
    p.add_argument("--say", help="Speak this text and exit (TTS smoke test).")
    args = p.parse_args()

    if not Path(args.config).exists():
        print(f"missing config: {args.config}", file=sys.stderr)
        sys.exit(1)
    cfg = _load_cfg(args.config)

    if args.say:
        speech = build_pipeline(cfg["voice"]["tts"], locale=cfg.get("i18n", {}).get("default_locale", "en"))
        print(f"engine: {speech.active_engine}")
        speech.say(args.say)
        speech.wait_until_idle()
        speech.close()
        return

    loop = VoiceLoop(cfg, args.core_url)
    try:
        asyncio.run(loop.run())
    except KeyboardInterrupt:
        print("bye")


if __name__ == "__main__":
    main()
