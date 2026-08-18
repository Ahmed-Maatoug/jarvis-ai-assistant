"""Wake word detection via openWakeWord.

Streams 16kHz mono audio in 80ms frames. Emits a wake event when confidence
crosses threshold. Falls back to no-op if the model isn't downloaded yet.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import numpy as np


class WakeWordDetector:
    def __init__(self, model_path: str, threshold: float = 0.5) -> None:
        self.threshold = threshold
        self.model_path = Path(model_path)
        self._model = None
        self._enabled = False
        self._load()

    def _load(self) -> None:
        if not self.model_path.exists():
            return
        try:
            from openwakeword.model import Model  # type: ignore

            self._model = Model(wakeword_models=[str(self.model_path)], inference_framework="onnx")
            self._enabled = True
        except Exception:  # noqa: BLE001
            self._enabled = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    def feed(self, frame_int16: np.ndarray) -> bool:
        """Feed one 80ms frame (1280 samples @ 16k). Return True on wake."""
        if not self._enabled or self._model is None:
            return False
        preds = self._model.predict(frame_int16)
        for _name, score in preds.items():
            if score >= self.threshold:
                return True
        return False

    def reset(self) -> None:
        if self._model is not None:
            self._model.reset()
