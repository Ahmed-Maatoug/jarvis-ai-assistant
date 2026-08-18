"""Silero VAD wrapper — used to detect end-of-utterance after wake."""

from __future__ import annotations

import numpy as np


class SileroVAD:
    def __init__(self, sample_rate: int = 16000, min_silence_ms: int = 700) -> None:
        self.sample_rate = sample_rate
        self.min_silence_ms = min_silence_ms
        self._model = None
        self._utils = None
        self._enabled = False
        self._load()

    def _load(self) -> None:
        try:
            import torch  # type: ignore

            model, utils = torch.hub.load(  # type: ignore
                repo_or_dir="snakers4/silero-vad",
                model="silero_vad",
                trust_repo=True,
            )
            self._model = model
            self._utils = utils
            self._enabled = True
        except Exception:  # noqa: BLE001
            # Fall back: energy-based VAD in `is_speech`
            self._enabled = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    def is_speech(self, frame_int16: np.ndarray) -> bool:
        if self._enabled and self._model is not None:
            import torch  # type: ignore

            audio = torch.from_numpy(frame_int16.astype(np.float32) / 32768.0)
            prob = float(self._model(audio, self.sample_rate).item())
            return prob >= 0.5
        # Fallback: RMS energy threshold
        rms = float(np.sqrt(np.mean(frame_int16.astype(np.float32) ** 2)))
        return rms > 500
