"""The sentence splitter decides when Jarvis starts talking, so it gets tests.

Cutting too eagerly produces stuttered half-sentences; cutting too late means
silence while the model writes. Both are audible, so the edges matter.
"""

import pytest

from jarvis_voice.tts.speech import clean_for_speech, split_sentences


def test_splits_on_terminator():
    out, rest = split_sentences("All systems online. Standing by.")
    assert out == ["All systems online.", "Standing by."]
    assert rest == ""


def test_holds_incomplete_tail():
    out, rest = split_sentences("Diagnostics complete. I found something odd")
    assert out == ["Diagnostics complete."]
    assert rest.strip() == "I found something odd"


def test_does_not_split_on_abbreviation():
    out, _rest = split_sentences("Report ready for Dr. Banner now.")
    assert not any(s.endswith("Dr.") for s in out)


def test_holds_inside_open_code_fence():
    buf = "Here is the script:\n```python\nprint('hi')\n"
    out, rest = split_sentences(buf)
    assert out == []
    assert rest == buf


def test_cuts_long_runon_so_speech_starts():
    runon = "I have been analysing the network topology " * 12
    out, _rest = split_sentences(runon)
    assert out, "a long clause with no terminator must still yield speech"
    assert len(out[0]) <= 340


@pytest.mark.parametrize(
    "raw,expected_absent",
    [
        ("Use the `run_shell` tool", "`"),
        ("See [the docs](https://x.com/y)", "https://"),
        ("**Important** note", "**"),
        ("## Heading", "#"),
    ],
)
def test_clean_strips_markup(raw, expected_absent):
    assert expected_absent not in clean_for_speech(raw)


def test_clean_omits_code_blocks():
    spoken = clean_for_speech("Result:\n```py\nx=1\n```\nDone.")
    assert "x=1" not in spoken
    assert "code omitted" in spoken


def test_arabic_terminator_splits():
    out, _rest = split_sentences("مرحبا بك؟ كل الأنظمة تعمل؟ ")
    assert len(out) == 2
