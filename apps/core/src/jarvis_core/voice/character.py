"""The Jarvis timbre — human voice with a machine underneath it.

Neural TTS gives a convincingly human read, which is most of the way there but
not the voice people mean by "Jarvis". That one is not a robot voice: fully
vocoding it destroys the performance and the warmth along with it. It is a
person with something synthetic layered under them.

So the chain is additive rather than destructive. A detuned copy of the voice
sits quietly beneath the original, which reads as "not quite one speaker". A
short comb delay adds the metallic resonance of a small enclosure. A very
shallow ring modulation puts an electronic edge on the consonants. Each is
individually almost inaudible; together they land somewhere synthetic while
every word stays perfectly clear.

Everything is tunable from config because "how robotic" is taste, and the
default is deliberately restrained — it is far easier to add more than to
recover speech that has been mangled.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np

from .. import logging as jlog

log = jlog.get(__name__)


@dataclass(slots=True)
class VoiceCharacter:
    """How much machine to mix into the voice. All depths are 0..1."""

    enabled: bool = True
    detune_cents: float = -14.0   # pitch of the ghost layer, in cents
    detune_mix: float = 0.34      # how loud the ghost sits under the voice
    comb_ms: float = 13.0         # metallic resonance, in milliseconds
    comb_mix: float = 0.22
    ring_hz: float = 74.0         # electronic edge on consonants
    ring_depth: float = 0.10
    presence_db: float = 3.0      # high-shelf lift, for crispness
    drive: float = 1.06           # gentle saturation before limiting

    @classmethod
    def from_config(cls, cfg: dict | None) -> "VoiceCharacter":
        if not cfg:
            return cls()
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in cfg.items() if k in known})


def _resample_linear(x: np.ndarray, ratio: float) -> np.ndarray:
    """Cheap resample. Used only for the detuned ghost, where artefacts are
    inaudible under the dry voice and a proper polyphase filter is overkill."""
    if ratio == 1.0 or x.size == 0:
        return x
    n = max(1, int(round(x.size / ratio)))
    src = np.linspace(0.0, x.size - 1.0, n)
    return np.interp(src, np.arange(x.size), x).astype(np.float32)


def _comb(x: np.ndarray, sr: int, delay_ms: float, mix: float) -> np.ndarray:
    """A single reflection. Short enough to colour the tone rather than echo."""
    delay = int(sr * delay_ms / 1000.0)
    if delay <= 0 or delay >= x.size:
        return x
    out = x.copy()
    out[delay:] += mix * x[:-delay]
    return out


def _high_shelf(x: np.ndarray, sr: int, gain_db: float, freq: float = 3200.0) -> np.ndarray:
    """Lift presence so the voice keeps its edge after the layers are mixed."""
    if abs(gain_db) < 0.01:
        return x
    try:
        from scipy.signal import butter, sosfilt
    except ImportError:
        return x
    sos = butter(2, min(freq, sr * 0.45), btype="highpass", fs=sr, output="sos")
    gain = 10 ** (gain_db / 20.0) - 1.0
    return x + gain * sosfilt(sos, x).astype(np.float32)


def _limit(x: np.ndarray, drive: float) -> np.ndarray:
    """Soft-clip then normalise. tanh keeps peaks controlled without the
    pumping a hard limiter would add to a voice this short."""
    y = np.tanh(x * drive).astype(np.float32)
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    return (y / peak * 0.97).astype(np.float32) if peak > 1e-6 else y


def apply(samples: np.ndarray, sr: int, character: VoiceCharacter) -> np.ndarray:
    """Run the chain over mono float32 audio in -1..1."""
    if not character.enabled or samples.size == 0:
        return samples

    dry = samples.astype(np.float32)
    out = dry.copy()

    # The ghost: same voice, slightly flat, quietly underneath. This is the
    # layer that stops it sounding like exactly one human being.
    if character.detune_mix > 0 and character.detune_cents != 0:
        ratio = 2.0 ** (character.detune_cents / 1200.0)
        ghost = _resample_linear(dry, ratio)
        if ghost.size < out.size:
            ghost = np.pad(ghost, (0, out.size - ghost.size))
        out += character.detune_mix * ghost[: out.size]

    if character.comb_mix > 0:
        out = _comb(out, sr, character.comb_ms, character.comb_mix)

    # Shallow AM. At this depth it is an edge on the consonants rather than an
    # audible tremolo — deeper than about 0.2 and it starts to sound broken.
    if character.ring_depth > 0:
        t = np.arange(out.size, dtype=np.float32) / sr
        carrier = np.sin(2 * np.pi * character.ring_hz * t, dtype=np.float32)
        out *= (1.0 - character.ring_depth) + character.ring_depth * carrier

    out = _high_shelf(out, sr, character.presence_db)
    return _limit(out, character.drive)


def _decode_mp3(data: bytes) -> tuple[np.ndarray, int]:
    """MP3 bytes to mono float32. Returns an empty array if it cannot be read."""
    import av

    with av.open(io.BytesIO(data)) as container:
        stream = container.streams.audio[0]
        sr = stream.rate or 24000
        chunks: list[np.ndarray] = []
        for frame in container.decode(stream):
            arr = frame.to_ndarray().astype(np.float32)
            if arr.ndim > 1:                       # planar or stereo
                arr = arr.mean(axis=0) if arr.shape[0] <= 2 else arr.ravel()
            chunks.append(arr)

    if not chunks:
        return np.zeros(0, dtype=np.float32), sr
    audio = np.concatenate(chunks)
    # Integer PCM decodes need scaling; float decodes are already in range.
    if np.max(np.abs(audio)) > 1.5:
        audio /= 32768.0
    return audio, sr


def _encode_mp3(samples: np.ndarray, sr: int) -> bytes:
    import av

    buf = io.BytesIO()
    with av.open(buf, mode="w", format="mp3") as container:
        stream = container.add_stream("mp3", rate=sr)
        pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = sr
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buf.getvalue()


def apply_to_mp3(data: bytes, character: VoiceCharacter) -> bytes:
    """Colour an MP3 utterance, returning MP3.

    Any failure returns the original audio untouched. A voice that sounds
    ordinary is a far better outcome than one that does not play at all.
    """
    if not character.enabled or not data:
        return data
    try:
        samples, sr = _decode_mp3(data)
        if samples.size == 0:
            return data
        return _encode_mp3(apply(samples, sr, character), sr) or data
    except Exception as exc:  # noqa: BLE001
        log.warning("tts.character_failed", error=str(exc)[:200])
        return data
