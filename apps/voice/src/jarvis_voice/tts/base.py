"""TTS engine interface + the shared audio clip type."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import numpy as np


@dataclass(slots=True)
class Clip:
    """Mono PCM audio ready for playback."""

    samples: np.ndarray  # int16
    sample_rate: int

    @property
    def duration_s(self) -> float:
        return len(self.samples) / float(self.sample_rate or 1)


@runtime_checkable
class TTSEngine(Protocol):
    name: str

    @property
    def available(self) -> bool:
        ...

    def synth(self, text: str, voice: str | None = None) -> Clip:
        ...
