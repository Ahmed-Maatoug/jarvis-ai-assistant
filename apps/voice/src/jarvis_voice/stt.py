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
        self._cpu_model_name = cpu_fallback_model

        # faster-whisper finds CUDA through nvidia-* wheels whose DLLs are not
        # on PATH. Core does this registration for its own copy; this process
        # is separate and was missing it, so the model built happily on cuda
        # and then died on cublas64_12.dll the first time anyone spoke.
        try:
            from jarvis_core.voice.stt import _register_cuda_dlls

            _register_cuda_dlls()
        except Exception:  # noqa: BLE001
            pass

        from faster_whisper import WhisperModel  # type: ignore

        try:
            self._model = WhisperModel(model, device=device, compute_type=compute_type)
            self._on_gpu = device == "cuda"
        except Exception:  # noqa: BLE001
            self._model = WhisperModel(cpu_fallback_model, device="cpu", compute_type="int8")
            self._on_gpu = False

    def _fall_back_to_cpu(self) -> None:
        from faster_whisper import WhisperModel  # type: ignore

        self._model = WhisperModel(self._cpu_model_name, device="cpu", compute_type="int8")
        self._on_gpu = False

    def transcribe(self, audio_int16: np.ndarray, sample_rate: int = 16000) -> tuple[str, str]:
        """Turn audio into words, on the GPU if that still works.

        The CUDA libraries fail at encode time rather than at load time, so a
        model that constructed fine can still die on the first real utterance.
        That used to take the whole voice process down with it — which is worse
        than being slow, because a crashed listener never recovers.
        """
        audio = audio_int16.astype(np.float32) / 32768.0
        for attempt in (1, 2):
            try:
                segments, info = self._model.transcribe(
                    audio,
                    language=self.language,
                    vad_filter=True,
                    beam_size=1,
                )
                text = " ".join(s.text.strip() for s in segments).strip()
                return text, (info.language or "en")
            except RuntimeError:
                if attempt == 2 or not self._on_gpu:
                    raise
                print("[stt] GPU transcription failed, falling back to CPU", flush=True)
                self._fall_back_to_cpu()
        return "", "en"
