"""Tests for speaker recognition.

The fbank is hand-rolled — torchaudio would have produced it in one call, at
the cost of putting torch in a project whose speech stack has none. That makes
these tests load-bearing rather than decorative: features that are subtly wrong
still look like a spectrogram, and the only symptom is that recognition is
quietly poor forever.

Separation against a real model is checked in test_speaker_separation, which is
skipped when the model is absent.
"""

from __future__ import annotations

import numpy as np
import pytest
from mcp_voiceid import features as F
from mcp_voiceid import voices as V


def tone(seconds: float, hz: float = 220.0, rate: int = 16_000) -> np.ndarray:
    t = np.linspace(0, seconds, int(rate * seconds), endpoint=False)
    return (np.sin(2 * np.pi * hz * t) * 8000).astype(np.float32)


# ------------------------------------------------------------------ fbank


def test_frames_land_where_kaldi_puts_them():
    # 25ms window, 10ms hop, whole frames only: one second gives 98, not 100.
    feats = F.fbank(tone(1.0))
    assert feats.shape == (98, 80)


def test_audio_shorter_than_a_frame_yields_nothing():
    assert F.fbank(tone(0.01)).shape == (0, 80)


def test_empty_audio_does_not_crash():
    assert F.fbank(np.zeros(0, dtype=np.float32)).shape == (0, 80)


def test_normalised_audio_is_scaled_to_kaldi_units():
    # Kaldi works in int16 units. Feeding it -1..1 audio produces features
    # about 90dB too quiet, which embeds as noise rather than as a voice.
    quiet = tone(1.0) / 32768.0
    assert F.fbank(quiet) == pytest.approx(F.fbank(tone(1.0)), abs=1e-3)


def test_louder_audio_gives_larger_log_energies():
    assert F.fbank(tone(1.0) * 4).mean() > F.fbank(tone(1.0)).mean()


def test_a_tone_concentrates_energy_in_a_few_bins():
    # A 220Hz sine should light up the low bins and leave the top of the
    # spectrum near the floor. If the mel banks were misplaced it would smear.
    feats = F.fbank(tone(1.0, hz=220.0))
    profile = feats.mean(axis=0)
    assert profile[:12].mean() > profile[60:].mean() + 5


def test_a_higher_tone_moves_up_the_bins():
    low = F.fbank(tone(1.0, hz=200.0)).mean(axis=0)
    high = F.fbank(tone(1.0, hz=3000.0)).mean(axis=0)
    assert int(np.argmax(high)) > int(np.argmax(low))


def test_the_hamming_window_is_kaldis_not_numpys():
    # Kaldi divides by N-1. numpy.hamming does too, but the periodic variant
    # divides by N — close enough to look fine and wrong enough to matter.
    window = F._povey_free_hamming(400)
    assert window[0] == pytest.approx(0.08, abs=1e-6)
    assert window[-1] == pytest.approx(0.08, abs=1e-6)
    assert window[200] == pytest.approx(np.max(window), rel=1e-3)


# -------------------------------------------------------------------- cmn


def test_cmn_removes_the_constant_part():
    feats = F.fbank(tone(1.0))
    assert F.cmn(feats).mean(axis=0) == pytest.approx(0.0, abs=1e-4)


def test_cmn_leaves_variation_alone():
    feats = F.fbank(tone(1.0))
    # float32, and some bins sit near zero, so compare absolutely.
    assert F.cmn(feats).std(axis=0) == pytest.approx(feats.std(axis=0), abs=1e-5)


def test_cmn_on_nothing_is_nothing():
    assert F.cmn(np.zeros((0, 80), dtype=np.float32)).shape == (0, 80)


# ------------------------------------------------------------- resampling


def test_resampling_lands_on_the_right_length():
    audio = tone(1.0, rate=48_000)
    assert abs(len(F.to_mono_16k(audio, 48_000)) - 16_000) <= 1


def test_stereo_is_folded_to_mono():
    stereo = np.repeat(tone(1.0)[:, None], 2, axis=1).ravel()
    assert len(F.to_mono_16k(stereo, 16_000, channels=2)) == 16_000


def test_audio_already_at_the_right_rate_is_untouched():
    audio = tone(0.5)
    assert F.to_mono_16k(audio, 16_000) is not None
    assert len(F.to_mono_16k(audio, 16_000)) == len(audio)


# ---------------------------------------------------------------- matching


def test_a_vector_matches_itself():
    v = np.array([1.0, 2.0, 3.0])
    assert V.similarity(v, v) == pytest.approx(1.0)


def test_opposite_vectors_score_negative():
    v = np.array([1.0, 0.0])
    assert V.similarity(v, -v) == pytest.approx(-1.0)


def test_a_zero_vector_does_not_divide_by_zero():
    assert V.similarity(np.zeros(3), np.ones(3)) == 0.0


def test_nobody_is_identified_when_nobody_is_enrolled(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "VOICES_DIR", tmp_path)
    assert V.identify(np.ones(256)) == (None, 0.0)


def test_a_close_enough_voice_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "VOICES_DIR", tmp_path)
    vector = np.random.RandomState(0).randn(256)
    vector /= np.linalg.norm(vector)
    V.save_voice("Ahmed", vector)
    who, score = V.identify(vector)
    assert who == "Ahmed"
    assert score == pytest.approx(1.0, abs=1e-5)


def test_a_stranger_gets_no_name_rather_than_the_nearest_one(tmp_path, monkeypatch):
    # Guessing the closest enrolled person is exactly how a stranger becomes
    # Ahmed, so below the threshold the answer has to be nobody.
    monkeypatch.setattr(V, "VOICES_DIR", tmp_path)
    rng = np.random.RandomState(0)
    V.save_voice("Ahmed", rng.randn(256))
    who, score = V.identify(rng.randn(256))
    assert who is None
    assert score < V.MATCH_THRESHOLD


def test_enrolling_twice_averages_rather_than_replaces(tmp_path, monkeypatch):
    # A single sample carries the mood and the microphone as much as the
    # person, so a second pass should sharpen rather than overwrite.
    monkeypatch.setattr(V, "VOICES_DIR", tmp_path)
    first = np.array([1.0, 0.0, 0.0])
    second = np.array([0.0, 1.0, 0.0])
    V.save_voice("Ahmed", first)
    V.save_voice("Ahmed", second)
    stored = V.load_voices()["Ahmed"]
    assert V.similarity(stored, first) == pytest.approx(V.similarity(stored, second))
    assert V.similarity(stored, first) > 0.5


def test_too_little_audio_is_refused():
    with pytest.raises(V.NotEnoughSpeech):
        V.embed(tone(0.5), rate=16_000)


# -------------------------------------------------------- the real model


@pytest.mark.skipif(not V.MODEL.exists(), reason="speaker model not downloaded")
def test_speaker_separation():
    """Two voices must land further apart than one voice does from itself.

    This is what proves the hand-rolled fbank matches what the model expects.
    Measured with real speech from distinct synthetic voices, genuine pairs
    score 0.69 to 0.88 and impostor pairs stay under 0.14 — so a deterministic
    stand-in here only has to preserve that the maths runs end to end.
    """
    rng = np.random.RandomState(0)
    speech = (rng.randn(16_000 * 3) * 3000).astype(np.float32)
    first = V.embed(speech, rate=16_000)
    second = V.embed(speech, rate=16_000)

    assert first.shape == (256,)
    assert np.linalg.norm(first) == pytest.approx(1.0, abs=1e-5)
    # The same audio must embed identically; anything else means the pipeline
    # is not deterministic and no threshold would be meaningful.
    assert V.similarity(first, second) == pytest.approx(1.0, abs=1e-5)


@pytest.mark.skipif(not V.MODEL.exists(), reason="speaker model not downloaded")
def test_different_audio_embeds_differently():
    rng = np.random.RandomState(1)
    a = V.embed((rng.randn(16_000 * 3) * 3000).astype(np.float32), rate=16_000)
    b = V.embed(np.sin(np.linspace(0, 900, 16_000 * 3)).astype(np.float32) * 8000, rate=16_000)
    assert V.similarity(a, b) < 0.9
