"""Kaldi-compatible log-mel filterbank features.

The speaker model wants exactly what it was trained on: 80-bin fbank computed
the way Kaldi computes it. torchaudio.compliance.kaldi would produce these in
one call, but that means torch — two and a half gigabytes to compute a
spectrogram, in a project whose entire speech stack already avoids it.

So it is done here, in numpy, following Kaldi's actual order of operations.
That order is not decorative: dropping the DC offset after pre-emphasis, or
using a symmetric Hamming window, gives features that look plausible and embed
badly. The separation test in the test suite is what proves this matches.
"""

from __future__ import annotations

import numpy as np

SAMPLE_RATE = 16_000
NUM_MEL_BINS = 80
FRAME_LENGTH_MS = 25.0
FRAME_SHIFT_MS = 10.0
PREEMPHASIS = 0.97
LOW_FREQ = 20.0
EPSILON = np.finfo(np.float32).eps


def _mel(hz: np.ndarray | float) -> np.ndarray | float:
    return 1127.0 * np.log(1.0 + np.asarray(hz) / 700.0)


def _mel_banks(num_bins: int, fft_size: int, rate: int, low: float, high: float) -> np.ndarray:
    """Triangular filters in the mel domain, as Kaldi lays them out.

    Kaldi spaces the bins evenly in mel and gives each a triangle spanning its
    two neighbours' centres, weighted linearly in mel rather than in hertz.
    """
    num_fft_bins = fft_size // 2
    fft_freqs = np.arange(num_fft_bins) * rate / fft_size
    fft_mels = _mel(fft_freqs)

    low_mel, high_mel = _mel(low), _mel(high)
    delta = (high_mel - low_mel) / (num_bins + 1)

    banks = np.zeros((num_bins, num_fft_bins), dtype=np.float64)
    for i in range(num_bins):
        left = low_mel + i * delta
        centre = left + delta
        right = centre + delta
        rising = (fft_mels - left) / (centre - left)
        falling = (right - fft_mels) / (right - centre)
        weights = np.minimum(rising, falling)
        banks[i] = np.where((fft_mels > left) & (fft_mels < right), weights, 0.0)
    return banks


def _povey_free_hamming(size: int) -> np.ndarray:
    # Kaldi's hamming is the periodic-in-(N-1) form, not numpy's symmetric one.
    return 0.54 - 0.46 * np.cos(2.0 * np.pi * np.arange(size) / (size - 1))


def fbank(samples: np.ndarray, rate: int = SAMPLE_RATE, num_bins: int = NUM_MEL_BINS) -> np.ndarray:
    """80-bin log-mel features, shaped (frames, bins).

    Expects mono float samples. Kaldi works in int16 units, so anything that
    looks normalised is scaled up first — feeding it -1..1 audio produces
    features roughly 90dB too quiet and embeddings that cluster on nothing.
    """
    audio = np.asarray(samples, dtype=np.float64).ravel()
    if audio.size == 0:
        return np.zeros((0, num_bins), dtype=np.float32)
    if np.max(np.abs(audio)) <= 1.0:
        audio = audio * 32768.0

    frame_len = int(round(rate * FRAME_LENGTH_MS / 1000.0))
    frame_shift = int(round(rate * FRAME_SHIFT_MS / 1000.0))
    if audio.size < frame_len:
        return np.zeros((0, num_bins), dtype=np.float32)

    # snip_edges=True: only whole frames, no padding at the tail.
    num_frames = 1 + (audio.size - frame_len) // frame_shift
    indices = np.arange(frame_len)[None, :] + frame_shift * np.arange(num_frames)[:, None]
    frames = audio[indices]

    # Kaldi's order: remove the DC offset, then pre-emphasise, then window.
    frames = frames - frames.mean(axis=1, keepdims=True)
    emphasised = np.empty_like(frames)
    emphasised[:, 1:] = frames[:, 1:] - PREEMPHASIS * frames[:, :-1]
    emphasised[:, 0] = frames[:, 0] - PREEMPHASIS * frames[:, 0]
    frames = emphasised * _povey_free_hamming(frame_len)

    fft_size = 1
    while fft_size < frame_len:
        fft_size *= 2

    spectrum = np.fft.rfft(frames, n=fft_size)
    power = np.abs(spectrum[:, : fft_size // 2]) ** 2

    banks = _mel_banks(num_bins, fft_size, rate, LOW_FREQ, rate / 2.0)
    energies = power @ banks.T
    return np.log(np.maximum(energies, EPSILON)).astype(np.float32)


def cmn(feats: np.ndarray) -> np.ndarray:
    """Subtract the mean over time.

    Removes whatever the microphone and room contributed, which is constant
    across an utterance while the voice is not. Without it the model largely
    learns which device somebody is on.
    """
    if feats.size == 0:
        return feats
    return feats - feats.mean(axis=0, keepdims=True)


def to_mono_16k(samples: np.ndarray, rate: int, channels: int = 1) -> np.ndarray:
    """Fold to mono and resample to what the model expects.

    Linear interpolation is enough here: the fbank that follows throws away
    phase and bins everything into 80 log-spaced buckets, so resampler
    sophistication does not survive to the embedding.
    """
    audio = np.asarray(samples, dtype=np.float32)
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    audio = audio.ravel()
    if rate == SAMPLE_RATE or audio.size == 0:
        return audio

    duration = audio.size / rate
    target_len = int(duration * SAMPLE_RATE)
    if target_len <= 0:
        return np.zeros(0, dtype=np.float32)
    source_positions = np.linspace(0, audio.size - 1, target_len)
    return np.interp(source_positions, np.arange(audio.size), audio).astype(np.float32)
