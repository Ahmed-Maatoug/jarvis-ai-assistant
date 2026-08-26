"""How a sentence should be said, not just which words are in it.

Jarvis reads everything at one rate and one pitch, which is why he sounds like
a machine reading a page rather than someone talking. A person speeds up
slightly when something is urgent, lifts at the end of a question, slows and
drops when delivering bad news, and warms up when something went well.

This works out those deltas from the sentence itself. It is deliberately small:
prosody nudges around the configured baseline, never a different voice and
never theatrical. The point is that he stops sounding flat, not that he starts
performing. Past about ±12% rate or ±8Hz pitch he stops sounding like Jarvis
and starts sounding like a narrator, so the bounds are hard.

The character layer — the detune and comb resonance that gives him the metallic
edge — is applied after this and is untouched by any of it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Hard bounds. Wider than this and the voice stops being recognisably his.
MAX_RATE = 12
MAX_PITCH = 8
MAX_VOLUME = 10


@dataclass(frozen=True, slots=True)
class Prosody:
    """Deltas applied on top of the configured baseline, as percentages/Hz."""

    rate: int = 0
    pitch: int = 0
    volume: int = 0
    #: What was recognised, for logging and for tests to assert against.
    mood: str = "neutral"

    def merged(self, base_rate: str, base_pitch: str, base_volume: str) -> tuple[str, str, str]:
        """Combine with the baseline into the strings edge-tts expects."""
        return (
            _fold(base_rate, self.rate, "%"),
            _fold(base_pitch, self.pitch, "Hz"),
            _fold(base_volume, self.volume, "%"),
        )


def _fold(base: str, delta: int, unit: str) -> str:
    match = re.match(r"^([+-]?\d+)", (base or "").strip())
    start = int(match.group(1)) if match else 0
    return f"{start + delta:+d}{unit}"


#: Something has gone wrong and he should sound like he knows it: slower,
#: lower, a little quieter. Urgency in a calm voice reads as competence.
_TROUBLE = (
    "failed", "failure", "error", "crashed", "crash", "stopped", "halted",
    "breach", "denied", "refused", "cannot", "could not", "unable",
    "lost", "down", "offline", "unreachable", "timeout", "timed out",
    "warning", "careful", "danger", "hazard", "corrupt", "broken",
)

#: Finished, working, found — lift slightly. Not celebration; just the
#: difference between reporting and reporting good news.
_GOOD = (
    "done", "finished", "complete", "completed", "ready", "working",
    "found", "recognised", "recognized", "connected", "restored",
    "passed", "succeeded", "confirmed", "welcome back", "good to",
)

#: Things that want the listener to act. Slightly faster and louder, because
#: this is the sentence he most needs you to actually hear.
_URGENT = (
    "now", "immediately", "right away", "stop", "wait", "careful",
    "about to", "before you", "you should", "needs you", "waiting on",
)

#: Uncertainty. Slower and a touch quieter — a hedge said briskly sounds
#: like a claim.
_HEDGED = (
    "probably", "possibly", "might", "may be", "not sure", "i think",
    "appears", "seems", "likely", "unclear", "cannot tell", "hard to say",
)


def _mentions(text: str, phrases: tuple[str, ...]) -> bool:
    lowered = f" {re.sub(r'[^a-z0-9 ]+', ' ', text.lower())} "
    return any(f" {p} " in lowered for p in phrases)


def read(sentence: str) -> Prosody:
    """Work out how this sentence wants to be said.

    Order matters: trouble outranks everything, because a sentence saying
    something failed should not be lifted just because it also contains the
    word "done".
    """
    text = (sentence or "").strip()
    if not text:
        return Prosody()

    if _mentions(text, _TROUBLE):
        return Prosody(rate=-6, pitch=-4, volume=-2, mood="concerned")

    if _mentions(text, _URGENT):
        return Prosody(rate=5, pitch=2, volume=4, mood="urgent")

    if _mentions(text, _HEDGED):
        return Prosody(rate=-4, pitch=-1, volume=-3, mood="hedged")

    if _mentions(text, _GOOD):
        return Prosody(rate=2, pitch=3, volume=2, mood="warm")

    # A question lifts at the end. edge-tts already does some of this from the
    # punctuation; a small pitch nudge makes it land.
    if text.endswith("?"):
        return Prosody(rate=0, pitch=3, mood="asking")

    # Emphasis, but only when it is not shouting — an all-caps line is usually
    # an acronym or a log excerpt, not excitement.
    if text.endswith("!") and not text.isupper():
        return Prosody(rate=3, pitch=4, volume=3, mood="emphatic")

    # A long sentence read at full tilt runs together. Easing off slightly is
    # what a person does without noticing.
    if len(text) > 180:
        return Prosody(rate=-3, mood="measured")

    return Prosody()


def clamp(prosody: Prosody) -> Prosody:
    """Keep him inside the range where he still sounds like himself."""
    return Prosody(
        rate=max(-MAX_RATE, min(MAX_RATE, prosody.rate)),
        pitch=max(-MAX_PITCH, min(MAX_PITCH, prosody.pitch)),
        volume=max(-MAX_VOLUME, min(MAX_VOLUME, prosody.volume)),
        mood=prosody.mood,
    )


def for_sentence(sentence: str) -> Prosody:
    return clamp(read(sentence))
