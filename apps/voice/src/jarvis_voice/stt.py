"""Speech-to-text via faster-whisper. GPU by default, CPU fallback."""

from __future__ import annotations

from typing import Iterable

import numpy as np


class WhisperSTT:
    def __init__(
        self,
        model: str = "large-v3",
        device: str = "cuda",
        compute_type: str = "int8_float16",
        cpu_fallback_model: str = "distil-small.en",
        language: str | None = None,
    ) -> None:
        self.language = None if language in (None, "", "auto") else language
        try:
            from faster_whisper import WhisperModel  # type: ignore

            self._model = WhisperModel(model, device=device, compute_type=compute_type)
        except Exception:
            from faster_whisper import WhisperModel  # type: ignore

            self._model = WhisperModel(cpu_fallback_model, device="cpu", compute_type="int8")

    def transcribe(self, audio_int16: np.ndarray, sample_rate: int = 16000) -> tuple[str, str]:
        audio = audio_int16.astype(np.float32) / 32768.0
        segments, info = self._model.transcribe(
            audio,
            language=self.language,
            vad_filter=True,
            beam_size=1,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        return text, (info.language or "en")
