"""Tests for the Jarvis voice timbre.

Nobody can unit-test whether something "sounds like Jarvis", so these assert
the properties that make it safe to ship: speech stays the same length, never
clips or goes non-finite, and any failure hands back the original audio rather
than silence. A voice that sounds ordinary is a much better outcome than a
voice that does not play.
"""

from __future__ import annotations

import numpy as np
import pytest
from jarvis_core.voice.character import VoiceCharacter, apply, apply_to_mp3


@pytest.fixture
def speechlike():
    """A voiced-sounding signal: a fundamental with harmonics and an envelope."""
    sr = 24000
    t = np.arange(sr) / sr
    tone = sum(np.sin(2 * np.pi * f * t) / (i + 1) for i, f in enumerate((120, 240, 480, 960)))
    envelope = np.abs(np.sin(2 * np.pi * 3 * t)) + 0.1
    return (tone * envelope * 0.3).astype(np.float32), sr


# ---------------------------------------------------------------- passthrough


def test_disabled_returns_the_signal_untouched(speechlike):
    audio, sr = speechlike
    out = apply(audio, sr, VoiceCharacter(enabled=False))
    assert np.array_equal(out, audio)


def test_empty_audio_is_handled(speechlike):
    _, sr = speechlike
    assert apply(np.zeros(0, dtype=np.float32), sr, VoiceCharacter()).size == 0


def test_disabled_mp3_is_returned_byte_for_byte():
    data = b"not really an mp3"
    assert apply_to_mp3(data, VoiceCharacter(enabled=False)) is data


def test_undecodable_audio_falls_back_to_the_original():
    # Better an unprocessed voice than an exception on the speech path.
    data = b"\x00\x01\x02 definitely not audio"
    assert apply_to_mp3(data, VoiceCharacter()) == data


def test_empty_bytes_are_not_processed():
    assert apply_to_mp3(b"", VoiceCharacter()) == b""


# ---------------------------------------------------------------- invariants


def test_length_is_preserved(speechlike):
    # Any change in duration would desynchronise sentence-by-sentence playback.
    audio, sr = speechlike
    assert apply(audio, sr, VoiceCharacter()).size == audio.size


def test_output_never_clips(speechlike):
    audio, sr = speechlike
    out = apply(audio, sr, VoiceCharacter())
    assert np.max(np.abs(out)) <= 1.0


def test_output_stays_finite(speechlike):
    audio, sr = speechlike
    assert np.all(np.isfinite(apply(audio, sr, VoiceCharacter())))


def test_a_loud_input_is_tamed_rather_than_distorted(speechlike):
    audio, sr = speechlike
    out = apply(audio * 8.0, sr, VoiceCharacter())
    assert np.max(np.abs(out)) <= 1.0
    assert np.all(np.isfinite(out))


def test_silence_stays_silent(speechlike):
    _, sr = speechlike
    out = apply(np.zeros(4000, dtype=np.float32), sr, VoiceCharacter())
    assert np.max(np.abs(out)) < 1e-6


# ---------------------------------------------------------------- it does something


def test_the_signal_is_actually_changed(speechlike):
    audio, sr = speechlike
    assert not np.allclose(apply(audio, sr, VoiceCharacter()), audio, atol=1e-4)


def test_speech_remains_recognisable(speechlike):
    # The whole design goal: audibly coloured, never mangled. A correlation
    # this high means the words survive; much below it and they would not.
    audio, sr = speechlike
    out = apply(audio, sr, VoiceCharacter())
    n = min(out.size, audio.size)
    assert float(np.corrcoef(out[:n], audio[:n])[0, 1]) > 0.6


def test_heavier_settings_move_further_from_the_original(speechlike):
    audio, sr = speechlike

    def distance(character):
        out = apply(audio, sr, character)
        n = min(out.size, audio.size)
        norm = out[:n] / (np.max(np.abs(out)) or 1)
        return float(np.mean((norm - audio[:n] / (np.max(np.abs(audio)) or 1)) ** 2))

    subtle = distance(VoiceCharacter(detune_mix=0.05, ring_depth=0.02, comb_mix=0.02))
    heavy = distance(VoiceCharacter(detune_mix=0.7, ring_depth=0.35, comb_mix=0.5))
    assert heavy > subtle


# ---------------------------------------------------------------- config


def test_defaults_are_restrained():
    # Easier to add machine than to recover mangled speech, so the shipped
    # defaults sit deliberately on the subtle side.
    c = VoiceCharacter()
    assert c.enabled is True
    assert c.ring_depth <= 0.2
    assert c.detune_mix < 0.5


def test_config_overrides_are_applied():
    c = VoiceCharacter.from_config({"ring_depth": 0.3, "enabled": False})
    assert c.ring_depth == 0.3
    assert c.enabled is False
    assert c.comb_ms == VoiceCharacter().comb_ms  # untouched keys keep defaults


def test_unknown_config_keys_are_ignored():
    # A stale key in jarvis.yaml must not stop Jarvis from speaking.
    c = VoiceCharacter.from_config({"ring_depth": 0.2, "reverb": 9, "nonsense": True})
    assert c.ring_depth == 0.2


def test_missing_config_gives_defaults():
    assert VoiceCharacter.from_config(None) == VoiceCharacter()
