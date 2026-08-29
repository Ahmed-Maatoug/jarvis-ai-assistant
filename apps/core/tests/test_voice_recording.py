"""Tests for recording what was said after the wake word.

This is the bug that made Jarvis appear deaf. Trailing silence was counted
from the moment the wake word fired, so the pause between "Hey Jarvis" and the
sentence itself was read as the end of an utterance that had never started.
Recording stopped after about seven hundred milliseconds and handed Whisper a
second of room tone.

What made it hard to see is that it looks like a broken microphone, while the
wake word that just fired is proof the microphone works. The log said:

    14:19:31 voice.1 | [wake]
    14:19:32 voice.1 | [you] (nothing heard)

One second apart, every time.
"""

from __future__ import annotations

import queue

import numpy as np
import pytest
from jarvis_voice.main import FRAME_SAMPLES, LEAD_IN_MS, VoiceLoop


class ScriptedVAD:
    """A VAD that reports a fixed pattern of speech and silence."""

    min_silence_ms = 700

    def __init__(self, pattern):
        self.pattern = list(pattern)
        self.at = 0

    def is_speech(self, frame):
        value = self.pattern[self.at] if self.at < len(self.pattern) else False
        self.at += 1
        return value


def record(pattern):
    """Frames of audio captured for a given speech pattern."""
    loop = VoiceLoop.__new__(VoiceLoop)
    loop.vad = ScriptedVAD(pattern)
    loop._audio_q = queue.Queue()
    # Plenty of audio available; the recorder decides when to stop.
    for _ in range(600):
        loop._audio_q.put(np.zeros(FRAME_SAMPLES, dtype=np.int16))
    return len(loop._record_utterance()) // FRAME_SAMPLES


#: Frames per second of audio, for writing the patterns readably.
PER_SECOND = 12  # 80ms frames


def test_a_pause_before_speaking_does_not_end_the_recording():
    """The actual bug.

    Saying the wake word and then drawing breath is how people speak. That
    pause used to end the recording before a word was said.
    """
    pattern = [False] * 19 + [True] * 30 + [False] * 20
    frames = record(pattern)
    assert frames > 40, (
        f"only {frames} frames captured — the pause before speaking ended it again"
    )


def test_speaking_immediately_still_works():
    frames = record([True] * 30 + [False] * 20)
    assert frames >= 30


def test_recording_stops_shortly_after_speech_ends():
    # A long tail feels like lag, so trailing silence stays short once there is
    # something to trail.
    frames = record([True] * 24 + [False] * 100)
    assert frames < 45, f"{frames} frames — the tail after speech is too long"


def test_a_false_wake_returns_nothing_rather_than_room_tone():
    # Several seconds of an empty room produces a confident transcription of a
    # cough. Returning nothing is the honest answer.
    assert record([False] * 300) == 0


def test_the_patience_window_is_long_enough_to_be_human():
    # Under about two seconds and the feature is unusable for anyone who does
    # not speak in a single breath.
    assert LEAD_IN_MS >= 2000


def test_silence_before_speech_is_kept_so_the_first_word_survives():
    # Whisper needs the attack of the first word. Trimming the lead-in
    # decapitates it: "turn on the light" becomes "on the light".
    pattern = [False] * 10 + [True] * 20 + [False] * 20
    assert record(pattern) > 20


@pytest.mark.parametrize("pause", [0, 5, 10, 19, 25])
def test_speech_is_captured_however_long_the_pause_before_it(pause):
    pattern = [False] * pause + [True] * 24 + [False] * 20
    frames = record(pattern)
    assert frames >= 24, f"a {pause * 0.08:.1f}s pause lost the speech after it"
