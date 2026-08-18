"""Concrete TTS engines, ordered by how natural they sound.

edge   — Microsoft Neural voices. Free, no API key, ~100 locales, genuinely
         natural prosody. Needs internet. Default for Jarvis.
kokoro — Local ONNX model (82M). Natural, fast on GPU, fully offline.
piper  — Local, tiny, always works. Noticeably synthetic; last resort.
"""

from __future__ import annotations

import asyncio
import io
import wave
from pathlib import Path

import numpy as np

from .base import Clip


def _wav_bytes_to_clip(raw: bytes) -> Clip:
    with wave.open(io.BytesIO(raw), "rb") as wf:
        rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
        width = wf.getsampwidth()
        channels = wf.getnchannels()
    if width != 2:
        raise ValueError(f"expected 16-bit PCM, got {width * 8}-bit")
    samples = np.frombuffer(frames, dtype=np.int16)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1).astype(np.int16)
    return Clip(samples=samples, sample_rate=rate)


def _mp3_bytes_to_clip(raw: bytes) -> Clip:
    """Decode MP3 via ffmpeg (already installed on this machine)."""
    import subprocess

    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
         "-f", "wav", "-acodec", "pcm_s16le", "-ac", "1", "-ar", "24000", "pipe:1"],
        input=raw,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return _wav_bytes_to_clip(proc.stdout)


class EdgeTTS:
    """Microsoft Edge Neural voices. Natural, free, multilingual, no API key."""

    name = "edge"

    def __init__(self, default_voice: str = "en-GB-RyanNeural", rate: str = "+0%", pitch: str = "+0Hz") -> None:
        self.default_voice = default_voice
        self.rate = rate
        self.pitch = pitch
        self._ok = False
        try:
            import edge_tts  # type: ignore  # noqa: F401

            self._ok = True
        except ImportError:
            self._ok = False

    @property
    def available(self) -> bool:
        return self._ok

    async def _synth_async(self, text: str, voice: str) -> bytes:
        import edge_tts  # type: ignore

        comm = edge_tts.Communicate(text, voice, rate=self.rate, pitch=self.pitch)
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)

    def synth(self, text: str, voice: str | None = None) -> Clip:
        if not self._ok:
            raise RuntimeError("edge-tts not installed")
        v = voice or self.default_voice
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop and loop.is_running():
            raise RuntimeError("EdgeTTS.synth called from a running loop; use a worker thread")
        raw = asyncio.run(self._synth_async(text, v))
        if not raw:
            raise RuntimeError("edge-tts returned no audio")
        return _mp3_bytes_to_clip(raw)


class KokoroTTS:
    """Local ONNX neural TTS. Natural and fully offline."""

    name = "kokoro"

    def __init__(self, model_path: str = "", voices_path: str = "", voice: str = "am_michael") -> None:
        self.voice = voice
        self._model = None
        self._ok = False
        try:
            from kokoro_onnx import Kokoro  # type: ignore

            mp, vp = Path(model_path), Path(voices_path)
            if mp.exists() and vp.exists():
                self._model = Kokoro(str(mp), str(vp))
                self._ok = True
        except Exception:  # noqa: BLE001
            self._ok = False

    @property
    def available(self) -> bool:
        return self._ok

    def synth(self, text: str, voice: str | None = None) -> Clip:
        if not self._ok or self._model is None:
            raise RuntimeError("kokoro not available")
        audio, rate = self._model.create(text, voice=voice or self.voice, speed=1.0, lang="en-us")
        samples = np.clip(np.asarray(audio) * 32767.0, -32768, 32767).astype(np.int16)
        return Clip(samples=samples, sample_rate=int(rate))


class PiperTTS:
    """Local, tiny, always-works fallback."""

    name = "piper"

    def __init__(self, voice_path: str = "") -> None:
        self.voice_path = Path(voice_path) if voice_path else None
        self._voice = None
        self._ok = False
        if self.voice_path and self.voice_path.exists():
            try:
                from piper.voice import PiperVoice  # type: ignore

                self._voice = PiperVoice.load(str(self.voice_path))
                self._ok = True
            except Exception:  # noqa: BLE001
                self._ok = False

    @property
    def available(self) -> bool:
        return self._ok

    def synth(self, text: str, voice: str | None = None) -> Clip:
        if not self._ok or self._voice is None:
            raise RuntimeError("piper voice not loaded")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            self._voice.synthesize(text, wf)
        return _wav_bytes_to_clip(buf.getvalue())
