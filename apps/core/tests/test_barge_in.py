"""Tests for talking over Jarvis.

The pipeline could always stop mid-sentence — `barge_in` has been there all
along. Nothing ever called it, because the listener skipped every frame while
he was speaking, so there was no way to notice being interrupted. The feature
was one condition away from existing.

The hard part is not detecting speech. It is not detecting *his* speech: there
is no echo cancellation in the path, so the loudspeaker feeds back into the
microphone and a naive VAD check makes Jarvis interrupt himself on his own
first syllable.
"""

from __future__ import annotations

import queue

import numpy as np
import pytest
from jarvis_voice.main import BARGE_FRAMES, BARGE_LEVEL, FRAME_SAMPLES, VoiceLoop


class AlwaysSpeech:
    min_silence_ms = 450

    def is_speech(self, frame):
        return True


class NeverSpeech:
    min_silence_ms = 450

    def is_speech(self, frame):
        return False


def loop(vad=None, level=BARGE_LEVEL):
    lp = VoiceLoop.__new__(VoiceLoop)
    lp.vad = vad or AlwaysSpeech()
    lp._audio_q = queue.Queue()
    lp._turn = None
    lp._barge = 0
    lp.barge_level = level
    return lp


def frame(peak: int) -> np.ndarray:
    out = np.zeros(FRAME_SAMPLES, dtype=np.int16)
    out[0] = peak
    return out


def test_sustained_loud_speech_interrupts():
    lp = loop()
    loud = frame(BARGE_LEVEL + 5000)
    triggered = [lp._interrupted(loud) for _ in range(BARGE_FRAMES)]
    assert triggered[-1], "talking over him did not register"
    assert not any(triggered[:-1]), "interrupted before the threshold was reached"


def test_his_own_voice_bleeding_back_does_not_interrupt_him():
    """The failure that makes barge-in unusable.

    Speaker bleed is speech by any VAD's reckoning. Only the level separates it
    from a person actually talking.
    """
    lp = loop()
    quiet = frame(BARGE_LEVEL // 3)
    assert not any(lp._interrupted(quiet) for _ in range(40))


def test_a_single_loud_bang_does_not_interrupt():
    # A door, a cough, a dropped mug. Loud, but not sustained.
    lp = loop()
    assert not lp._interrupted(frame(30000))
    assert not lp._interrupted(frame(30000))


def test_the_run_of_frames_has_to_be_unbroken():
    # Loud, quiet, loud, quiet is a noisy room rather than somebody speaking.
    lp = loop()
    for _ in range(20):
        assert not lp._interrupted(frame(30000))
        assert not lp._interrupted(frame(10))


def test_loud_noise_that_is_not_speech_is_ignored():
    # Music and a slammed door clear the level bar but are not speech.
    lp = loop(vad=NeverSpeech())
    assert not any(lp._interrupted(frame(30000)) for _ in range(40))


def test_the_threshold_is_configurable_because_rooms_differ():
    # On loud speakers the default will occasionally trip, which is why this is
    # a setting and not a constant.
    lp = loop(level=100)
    loud = frame(500)
    assert any(lp._interrupted(loud) for _ in range(BARGE_FRAMES))


def test_nothing_is_being_answered_before_a_turn_starts():
    lp = loop()
    assert not lp._answering()


@pytest.mark.asyncio
async def test_cutting_off_stops_speech_and_cancels_the_turn():
    """Both halves, or it reads as Jarvis ignoring you and then arguing.

    Silencing the speaker while the model keeps streaming means the next
    sentence starts playing a moment later.
    """
    import asyncio

    stopped = []

    class Speech:
        def barge_in(self):
            stopped.append(True)

    async def long_answer():
        await asyncio.sleep(30)

    lp = loop()
    lp.speech = Speech()
    lp._turn = asyncio.create_task(long_answer())

    await lp._cut_off()

    assert stopped, "the speaker was not silenced"
    assert lp._turn is None
    assert lp._barge == 0, "the counter must reset or the next frame re-triggers"


@pytest.mark.asyncio
async def test_cutting_off_is_safe_when_nothing_is_happening():
    class Speech:
        def barge_in(self):
            pass

    lp = loop()
    lp.speech = Speech()
    await lp._cut_off()   # must not raise
