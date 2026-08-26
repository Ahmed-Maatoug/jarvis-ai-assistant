"""Tests for how a sentence gets said.

Jarvis read everything at one rate and one pitch, which is what made him sound
like a page being read rather than someone talking. These pin the two things
that matter: that the reading matches the sentence, and that it never wanders
far enough to stop sounding like him.

The bounds are the load-bearing part. Expressiveness that drifts is worse than
none, because the voice stops being a recognisable person.
"""

from __future__ import annotations

import pytest
from jarvis_core.voice.expression import (
    MAX_PITCH,
    MAX_RATE,
    MAX_VOLUME,
    Prosody,
    for_sentence,
)


# ------------------------------------------------------------------ reading


def test_trouble_is_delivered_slower_and_lower():
    # Urgency said calmly reads as competence; said fast it reads as panic.
    p = for_sentence("The render failed and the sleeve halted.")
    assert p.mood == "concerned"
    assert p.rate < 0
    assert p.pitch < 0


def test_good_news_lifts():
    p = for_sentence("Done — the survey finished and everything is ready.")
    assert p.mood == "warm"
    assert p.pitch > 0


def test_a_question_rises():
    p = for_sentence("Shall I go ahead?")
    assert p.mood == "asking"
    assert p.pitch > 0


def test_something_that_wants_acting_on_is_brisker():
    p = for_sentence("You should stop the trade now.")
    assert p.mood == "urgent"
    assert p.rate > 0
    assert p.volume > 0


def test_a_hedge_is_not_said_briskly():
    # A hedge delivered at speed sounds like a claim.
    p = for_sentence("It might possibly be the network.")
    assert p.mood == "hedged"
    assert p.rate < 0


def test_an_ordinary_sentence_is_left_alone():
    p = for_sentence("Opening Notepad.")
    assert p.mood == "neutral"
    assert (p.rate, p.pitch, p.volume) == (0, 0, 0)


def test_a_long_sentence_eases_off():
    p = for_sentence("The " + "very " * 60 + "long explanation.")
    assert p.mood == "measured"
    assert p.rate < 0


def test_trouble_outranks_good_news():
    # "Done" appearing in a sentence about a failure must not lift it.
    p = for_sentence("The backup is done but the restore failed.")
    assert p.mood == "concerned"


def test_shouting_is_not_treated_as_excitement():
    # An all-caps line is usually an acronym or a log excerpt.
    p = for_sentence("HTTP 500 ERROR!")
    assert p.mood != "emphatic"


def test_empty_text_is_neutral():
    assert for_sentence("").mood == "neutral"
    assert for_sentence("   ").rate == 0


# ------------------------------------------------------------------- bounds


@pytest.mark.parametrize(
    "sentence",
    [
        "The render failed and the sleeve halted.",
        "Done — everything is ready.",
        "You should stop the trade now.",
        "Shall I go ahead?",
        "It might possibly be the network.",
        "Opening Notepad.",
    ],
)
def test_nothing_wanders_outside_the_bounds(sentence):
    p = for_sentence(sentence)
    assert abs(p.rate) <= MAX_RATE
    assert abs(p.pitch) <= MAX_PITCH
    assert abs(p.volume) <= MAX_VOLUME


def test_an_extreme_reading_is_clamped():
    from jarvis_core.voice.expression import clamp

    p = clamp(Prosody(rate=90, pitch=-70, volume=50))
    assert p.rate == MAX_RATE
    assert p.pitch == -MAX_PITCH
    assert p.volume == MAX_VOLUME


# ------------------------------------------------------- merging with base


def test_deltas_are_applied_on_top_of_the_configured_baseline():
    # The baseline is what makes him Jarvis; expression moves around it rather
    # than replacing it.
    rate, pitch, volume = Prosody(rate=-6, pitch=-4, volume=-2).merged("+2%", "-6Hz", "+8%")
    assert rate == "-4%"
    assert pitch == "-10Hz"
    assert volume == "+6%"


def test_a_neutral_reading_reproduces_the_baseline():
    rate, pitch, volume = Prosody().merged("+2%", "-6Hz", "+8%")
    assert (rate, pitch, volume) == ("+2%", "-6Hz", "+8%")


def test_a_missing_baseline_is_treated_as_zero():
    rate, pitch, volume = Prosody(rate=3).merged("", "", "")
    assert rate == "+3%"
    assert pitch == "+0Hz"


def test_the_baseline_survives_an_odd_format():
    rate, _, _ = Prosody(rate=1).merged("2%", "-6Hz", "+8%")
    assert rate == "+3%"
