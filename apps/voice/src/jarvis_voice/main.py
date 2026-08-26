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

    def _audio_cb(self, indata, frames, time, status) -> None:  # noqa: ANN001
        if status:
            return
        self._audio_q.put((indata[:, 0] * 32768).clip(-32768, 32767).astype(np.int16).copy())

    def _record_utterance(self, max_seconds: int = 15) -> np.ndarray:
        chunks: list[np.ndarray] = []
        silent = 0
        max_frames = int(max_seconds * SAMPLE_RATE / FRAME_SAMPLES)
        needed = max(1, int(self.vad.min_silence_ms * SAMPLE_RATE / 1000 / FRAME_SAMPLES))
        for _ in range(max_frames):
            frame = self._audio_q.get()
            chunks.append(frame)
            if self.vad.is_speech(frame):
                silent = 0
            else:
                silent += 1
                if silent >= needed and len(chunks) > needed:
                    break
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.int16)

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
            print("[you] (nothing heard)", flush=True)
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
        stream.start()
        try:
            while True:
                frame = self._audio_q.get()
                if not self.wake.enabled:
                    await asyncio.sleep(0.5)
                    continue
                # Don't let Jarvis's own speech re-trigger the wake word.
                if self.speech.is_speaking:
                    continue
                if self.wake.feed(frame):
                    print("[wake]", flush=True)
                    self.wake.reset()
                    audio = self._record_utterance()
                    await self._handle_utterance(audio)
        finally:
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
