"""Tests for the shot-script parser.

One rule matters more than the rest: bracketed direction is never spoken. A
narrator reading "[Visuals: the sun churning]" aloud ruins the take, and it is
the easiest mistake for a pipeline like this to make silently.
"""

from __future__ import annotations

import pytest
from mcp_video.script import parse

SAMPLE = """
[Scene 1]
Narrator: Ninety-three million miles away, the sun breathes out a storm.
[Visuals: the sun's surface churning -> the camera drifts back. Exact visible text: 93 MILLION MILES.]

[Scene 2]
Emma: Look at that.
Narrator: This is the aurora.
[Visuals: green curtains over an icy lake]
"""


def test_scenes_are_split_on_markers():
    assert len(parse(SAMPLE).scenes) == 2


def test_speakers_map_to_separate_voices():
    assert parse(SAMPLE).speakers == ["Narrator", "Emma"]


def test_direction_is_never_spoken():
    for scene in parse(SAMPLE).scenes:
        for line in scene.spoken:
            assert "[" not in line.text
            assert "Visuals" not in line.text


def test_visual_beats_split_on_arrows():
    assert len(parse(SAMPLE).scenes[0].visuals[0].beats) == 2


@pytest.mark.parametrize("arrow", ["->", "=>", "\u2192"])
def test_every_arrow_form_splits(arrow):
    script = parse(f"[Scene 1]\nNarrator: hi.\n[Visuals: a {arrow} b]")
    assert len(script.scenes[0].visuals[0].beats) == 2


def test_on_screen_text_is_kept_verbatim():
    assert parse(SAMPLE).scenes[0].on_screen_text == "93 MILLION MILES"


def test_a_scene_without_on_screen_text_reports_empty():
    assert parse(SAMPLE).scenes[1].on_screen_text == ""


def test_inline_direction_is_stripped_from_speech():
    script = parse("[Scene 1]\nNarrator: The sun [Visuals: a flare] burns.")
    # Whitespace is collapsed, so the voice does not stumble over the gap.
    assert script.scenes[0].spoken[0].text == "The sun burns."
    assert script.scenes[0].visuals


def test_a_colon_inside_a_sentence_is_not_a_speaker():
    script = parse("[Scene 1]\nNarrator: he said: run.")
    line = script.scenes[0].spoken[0]
    assert line.speaker == "Narrator"
    assert line.text == "he said: run."


def test_a_line_with_no_speaker_goes_to_the_narrator_with_a_warning():
    script = parse("[Scene 1]\nJust some words with no speaker.")
    assert script.scenes[0].spoken[0].speaker == "Narrator"
    assert any("no speaker" in w for w in script.warnings)


def test_a_script_with_no_scene_markers_still_parses():
    script = parse("Narrator: one line, no markers.")
    assert len(script.scenes) == 1


def test_missing_visuals_are_warned_about_not_fatal():
    script = parse("[Scene 1]\nNarrator: nothing to see.")
    assert script.scenes[0].spoken
    assert any("no [Visuals" in w for w in script.warnings)


def test_runtime_is_estimated_from_word_count():
    script = parse(SAMPLE)
    assert script.word_count > 0
    assert 0 < script.estimated_seconds() < 120


def test_an_empty_script_warns_rather_than_crashing():
    assert "empty" in " ".join(parse("").warnings)
