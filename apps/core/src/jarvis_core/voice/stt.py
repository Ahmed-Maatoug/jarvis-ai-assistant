"""Server-side speech-to-text.

The phone records audio and posts it here rather than transcribing in-browser:
the browser SpeechRecognition API is unavailable on iOS Safari and mediocre for
non-English, whereas Whisper on the RTX 3060 handles ~100 languages and the
model is already loaded for the desktop voice loop.

The model is loaded lazily on first request (several seconds, once) so core
still starts instantly.
"""

from __future__ import annotations

import asyncio
import time
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import logging as jlog

log = jlog.get(__name__)


def _register_cuda_dlls() -> None:
    """Put pip-installed CUDA runtime DLLs on the Windows search path.

    `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` drop their DLLs inside
    site-packages, which Windows does not search. Without this, ctranslate2
    reports "cublas64_12.dll is not found" even though the package is present.
    """
    if not sys.platform.startswith("win"):
        return
    try:
        import nvidia
    except ImportError:
        return

    found: list[str] = []
    for base in getattr(nvidia, "__path__", []):
        for dll_dir in Path(base).glob("*/bin"):
            if dll_dir.is_dir():
                found.append(str(dll_dir))

    if not found:
        return

    for d in found:
        try:
            os.add_dll_directory(d)
        except (OSError, AttributeError):
            pass

    # add_dll_directory alone is not enough: ctranslate2 resolves cuBLAS lazily
    # with a plain LoadLibrary, which searches PATH rather than the directories
    # registered above. Prepending is what actually makes the GPU path work.
    existing = os.environ.get("PATH", "")
    missing = [d for d in found if d.lower() not in existing.lower()]
    if missing:
        os.environ["PATH"] = os.pathsep.join([*missing, existing])

    log.info("stt.cuda_dlls_registered", dirs=len(found))


def _decode_to_wav(raw: bytes, suffix: str = ".webm") -> bytes:
    """Browsers hand us webm/opus or mp4/aac; Whisper wants 16k mono PCM."""
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / f"in{suffix}"
        src.write_bytes(raw)
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(src),
             "-f", "wav", "-acodec", "pcm_s16le", "-ac", "1", "-ar", "16000", "pipe:1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:300])
        return proc.stdout


class SpeechToText:
    def __init__(
        self,
        model: str = "large-v3",
        device: str = "cuda",
        compute_type: str = "int8_float16",
        cpu_fallback_model: str = "small",
        language: str | None = None,
        allowed_languages: list[str] | None = None,
        min_language_probability: float = 0.6,
        default_language: str = "en",
    ) -> None:
        self._model_name = model
        self._device = device
        self._compute_type = compute_type
        self._cpu_fallback = cpu_fallback_model
        self._language = None if language in (None, "", "auto") else language
        # Whisper will happily claim a two-word English clip is Javanese. Since
        # we know which languages the user actually speaks, anything outside
        # that set is a detection failure rather than a real answer.
        self._allowed = {c.lower() for c in (allowed_languages or [])}
        self._min_prob = min_language_probability
        self._default_language = default_language
        self._model = None
        self._lock = asyncio.Lock()
        self.active_device = "unloaded"

    def _load(self) -> None:
        # Must precede the faster_whisper import: ctranslate2's native extension
        # resolves cublas/cudnn at import time, so registering the directories
        # afterwards is too late and CUDA silently stays unavailable.
        if self._device != "cpu":
            _register_cuda_dlls()

        import numpy as np
        from faster_whisper import WhisperModel  # heavy import, deferred

        def _warmup(model) -> None:
            """Force one real inference.

            Constructing a CUDA model succeeds even when cuBLAS/cuDNN are
            missing — the failure only surfaces on the first actual transcribe.
            Without this probe the fallback never fires and every request 500s.
            """
            list(model.transcribe(np.zeros(16000, dtype=np.float32), beam_size=1)[0])

        if self._device != "cpu":
            try:
                model = WhisperModel(
                    self._model_name, device=self._device, compute_type=self._compute_type
                )
                _warmup(model)
                self._model = model
                self.active_device = self._device
                log.info("stt.loaded", model=self._model_name, device=self._device)
                return
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "stt.gpu_unavailable",
                    error=str(exc)[:200],
                    hint="pip install nvidia-cublas-cu12 nvidia-cudnn-cu12",
                    falling_back_to="cpu",
                )

        model = WhisperModel(self._cpu_fallback, device="cpu", compute_type="int8")
        _warmup(model)
        self._model = model
        self.active_device = "cpu"
        log.info("stt.loaded", model=self._cpu_fallback, device="cpu")

    def _transcribe_sync(self, wav: bytes) -> tuple[str, str]:
        import io

        import numpy as np
        import wave as wavelib

        with wavelib.open(io.BytesIO(wav), "rb") as wf:
            frames = wf.readframes(wf.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if audio.size == 0:
            return "", "en"

        assert self._model is not None

        def run(lang: str | None):
            segments, info = self._model.transcribe(
                audio,
                language=lang,
                vad_filter=True,
                beam_size=5 if lang is None else 1,
                # Whisper hallucinates confident text from silence; these make it
                # return nothing instead of inventing a sentence.
                no_speech_threshold=0.6,
                condition_on_previous_text=False,
            )
            return " ".join(s.text.strip() for s in segments).strip(), info

        text, info = run(self._language)
        detected = (info.language or self._default_language).lower()
        prob = float(getattr(info, "language_probability", 1.0) or 1.0)

        # Only second-guess when the language was auto-detected.
        if self._language is None:
            unexpected = bool(self._allowed) and detected not in self._allowed
            unsure = prob < self._min_prob
            if unexpected or unsure:
                fallback = self._default_language
                log.info(
                    "stt.language_rejected",
                    detected=detected,
                    probability=round(prob, 2),
                    reason="not_allowed" if unexpected else "low_confidence",
                    retried_as=fallback,
                )
                retried, _ = run(fallback)
                # Keep the retry only if it actually produced something; a blank
                # result means the clip was unusable either way.
                if retried:
                    return retried, fallback
                return text, fallback

        return text, detected

    async def ensure_loaded(self) -> None:
        """Load the model once, safely.

        Warm-up used to call `_load` directly while requests took it through the
        lock, so a slow first request could start a *second* load of a
        multi-gigabyte model concurrently with the first. Both then crawled.
        """
        async with self._lock:
            if self._model is None:
                await asyncio.to_thread(self._load)

    async def transcribe(self, raw: bytes, suffix: str = ".webm") -> tuple[str, str]:
        # Serialised: one Whisper model, and concurrent GPU decodes on a 6GB
        # card would contend for VRAM.
        t0 = time.perf_counter()
        async with self._lock:
            t_lock = time.perf_counter()
            if self._model is None:
                await asyncio.to_thread(self._load)
            t_load = time.perf_counter()
            wav = await asyncio.to_thread(_decode_to_wav, raw, suffix)
            t_dec = time.perf_counter()
            result = await asyncio.to_thread(self._transcribe_sync, wav)
            t_tr = time.perf_counter()

        log.info(
            "stt.timing",
            wait_ms=int((t_lock - t0) * 1000),
            load_ms=int((t_load - t_lock) * 1000),
            decode_ms=int((t_dec - t_load) * 1000),
            transcribe_ms=int((t_tr - t_dec) * 1000),
        )
        return result


_stt: SpeechToText | None = None


def get_stt(**kwargs) -> SpeechToText:
    global _stt
    if _stt is None:
        _stt = SpeechToText(**kwargs)
    return _stt
