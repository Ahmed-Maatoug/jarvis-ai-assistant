"""Recognising who is speaking.

Deliberately the same shape as the face side: an embedding model, cosine
similarity, one .npy per person on disk. Enrolling a voice and enrolling a face
should feel like the same operation, and a mismatch that has to be identified
is either a face or a voice depending only on what the room gave us.

WeSpeaker ResNet34-LM under onnxruntime, because the project's speech stack has
no torch in it and there is no reason to add one to compare two vectors.
"""

from __future__ import annotations

import io
import wave
from pathlib import Path

import numpy as np

from .features import cmn, fbank, to_mono_16k

MODELS_DIR = Path("data/models")
MODEL = MODELS_DIR / "voxceleb_resnet34_LM.onnx"
VOICES_DIR = Path("data/voices")

#: Cosine similarity above which two utterances are called the same person.
#: WeSpeaker's own threshold for this model sits near 0.5; measured across
#: distinct synthetic voices, impostor pairs land under 0.3 and genuine pairs
#: over 0.7, so 0.5 has room on both sides.
MATCH_THRESHOLD = 0.5

#: Shorter than this there is not enough voice to be sure of anybody. Speaker
#: embeddings degrade sharply below a couple of seconds.
MIN_SECONDS = 1.5

_session = None


class ModelMissing(RuntimeError):
    """The speaker model is not on disk."""


class NotEnoughSpeech(ValueError):
    """Too little audio to identify anyone from."""


def model_present() -> tuple[bool, str]:
    if MODEL.exists():
        return True, ""
    return False, (
        f"speaker model not found at {MODEL}. Download "
        "voxceleb_resnet34_LM.onnx from the Wespeaker repo on Hugging Face."
    )


def _get_session():
    global _session
    if _session is None:
        ok, why = model_present()
        if not ok:
            raise ModelMissing(why)
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.log_severity_level = 3
        _session = ort.InferenceSession(
            str(MODEL), options, providers=["CPUExecutionProvider"]
        )
    return _session


def embed(samples: np.ndarray, rate: int = 16_000, channels: int = 1) -> np.ndarray:
    """A 256-dimensional vector describing the voice, not the words."""
    audio = to_mono_16k(samples, rate, channels)
    if audio.size / 16_000 < MIN_SECONDS:
        raise NotEnoughSpeech(
            f"needs at least {MIN_SECONDS:g}s of speech, got {audio.size / 16_000:.1f}s"
        )

    feats = cmn(fbank(audio))
    if feats.shape[0] == 0:
        raise NotEnoughSpeech("no frames could be computed from that audio")

    session = _get_session()
    out = session.run(None, {"feats": feats[None, ...].astype(np.float32)})[0][0]
    norm = np.linalg.norm(out)
    return (out / norm) if norm else out


def pcm_to_samples(pcm: bytes, width: int = 2) -> np.ndarray:
    dtype = {1: np.int8, 2: np.int16, 4: np.int32}[width]
    return np.frombuffer(pcm, dtype=dtype).astype(np.float32)


def wav_to_samples(data: bytes) -> tuple[np.ndarray, int, int]:
    with wave.open(io.BytesIO(data)) as w:
        frames = w.readframes(w.getnframes())
        return pcm_to_samples(frames, w.getsampwidth()), w.getframerate(), w.getnchannels()


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    return float(np.dot(a, b) / denominator) if denominator else 0.0


def save_voice(name: str, vector: np.ndarray) -> Path:
    """Store a voiceprint, averaging with anything already there.

    A second enrolment should make somebody easier to recognise rather than
    replacing what was learned from the first — a single sample carries the mood
    and the microphone as much as the person.
    """
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    path = VOICES_DIR / f"{name}.npy"
    if path.exists():
        existing = np.load(path)
        vector = existing + vector
        norm = np.linalg.norm(vector)
        if norm:
            vector = vector / norm
    np.save(path, vector)
    return path


def load_voices() -> dict[str, np.ndarray]:
    if not VOICES_DIR.exists():
        return {}
    return {p.stem: np.load(p) for p in sorted(VOICES_DIR.glob("*.npy"))}


def identify(vector: np.ndarray) -> tuple[str | None, float]:
    """Who this sounds like, and how much.

    Returns no name rather than the closest one when nothing clears the
    threshold: "someone I do not know" is a useful answer, and guessing the
    nearest enrolled person is how a stranger becomes Ahmed.
    """
    known = load_voices()
    if not known:
        return None, 0.0
    scored = [(name, similarity(vector, vec)) for name, vec in known.items()]
    name, score = max(scored, key=lambda pair: pair[1])
    return (name, score) if score >= MATCH_THRESHOLD else (None, score)
