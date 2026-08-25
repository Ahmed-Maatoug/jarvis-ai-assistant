"""Parsing the shot script.

The format separates three things that must never be confused: who speaks,
what they say, and what the camera does. Everything in brackets is direction
and is never voiced — that rule is the whole point of the format, because a
narrator reading "[Visuals: the sun's surface churning]" aloud ruins a take,
and it is the single easiest mistake for a pipeline to make.

    [Scene 1]
    Narrator: Ninety-three million miles away, the sun breathes out a storm.
    [Visuals: the sun churning with orange plasma -> the camera drifts back.
     Exact visible text: 93 MILLION MILES.]

Speakers map to voices, so `Emma:` and `Narrator:` become different casting
rather than different formatting. Visual beats are split on arrows, since that
is how the format expresses "this, then that" within one shot, and each beat
becomes a timed segment of the scene rather than a single static image.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Scene markers: [Scene 1], [SCENE 2], [Scene 3 - the lab]
_SCENE = re.compile(r"^\s*\[\s*scene\b[^\]]*\]\s*$", re.IGNORECASE)

# A spoken line: a speaker name, a colon, then the words.
# The name is deliberately restrictive — it must not swallow a sentence that
# merely contains a colon, e.g. "Narrator: he said: run."
_SPOKEN = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 '._-]{0,31}?)\s*:\s*(.+)$")

# Any bracketed direction. Visuals are the common case; others are tolerated
# and kept as direction rather than rejected.
_BRACKET = re.compile(r"\[([^\]]*)\]", re.DOTALL)
_VISUALS = re.compile(r"^\s*visuals?\s*:\s*(.*)$", re.IGNORECASE | re.DOTALL)

# On-screen text, which is content rather than direction and must survive
# verbatim — case included, since these are usually set in capitals.
_ON_SCREEN = re.compile(
    r"exact\s+visible\s+text\s*:\s*(.+?)\s*\.?\s*$", re.IGNORECASE | re.DOTALL
)

# Beats within one visual direction, written with an arrow.
_BEAT_SPLIT = re.compile(r"\s*(?:->|=>|→)\s*")


@dataclass(slots=True)
class Spoken:
    speaker: str
    text: str

    @property
    def words(self) -> int:
        return len(self.text.split())


@dataclass(slots=True)
class Visual:
    """Direction for one shot: what is seen, and any text shown on screen."""

    description: str
    beats: list[str] = field(default_factory=list)
    on_screen_text: str = ""

    @classmethod
    def parse(cls, body: str) -> "Visual":
        text = " ".join(body.split())

        on_screen = ""
        if (m := _ON_SCREEN.search(text)) is not None:
            on_screen = m.group(1).strip().rstrip(".").strip()
            text = text[: m.start()].strip().rstrip(".").strip()

        beats = [b.strip() for b in _BEAT_SPLIT.split(text) if b.strip()]
        return cls(description=text, beats=beats or ([text] if text else []),
                   on_screen_text=on_screen)


@dataclass(slots=True)
class Scene:
    index: int
    heading: str = ""
    spoken: list[Spoken] = field(default_factory=list)
    visuals: list[Visual] = field(default_factory=list)
    direction: list[str] = field(default_factory=list)

    @property
    def narration(self) -> str:
        return " ".join(s.text for s in self.spoken)

    @property
    def on_screen_text(self) -> str:
        for v in self.visuals:
            if v.on_screen_text:
                return v.on_screen_text
        return ""

    @property
    def beats(self) -> list[str]:
        out: list[str] = []
        for v in self.visuals:
            out.extend(v.beats)
        return out


@dataclass(slots=True)
class Script:
    scenes: list[Scene] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def speakers(self) -> list[str]:
        seen: list[str] = []
        for scene in self.scenes:
            for line in scene.spoken:
                if line.speaker not in seen:
                    seen.append(line.speaker)
        return seen

    @property
    def word_count(self) -> int:
        return sum(line.words for scene in self.scenes for line in scene.spoken)

    def estimated_seconds(self, words_per_minute: float = 155.0) -> float:
        """Rough runtime from word count.

        Narration lands near 150-165 wpm; this is for telling someone their
        script is four minutes rather than ten before anything is rendered.
        """
        return self.word_count / words_per_minute * 60.0


def parse(text: str) -> Script:
    """Parse a shot script into scenes.

    Lenient by design. A script with no scene markers at all becomes one scene,
    and lines with no speaker are attributed to the narrator, because a script
    that nearly fits the format should still produce a video rather than an
    error — but every assumption made is reported in `warnings`.
    """
    script = Script()
    current: Scene | None = None

    def ensure_scene() -> Scene:
        nonlocal current
        if current is None:
            current = Scene(index=len(script.scenes) + 1)
            script.scenes.append(current)
        return current

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue

        if _SCENE.match(line):
            current = Scene(index=len(script.scenes) + 1, heading=line.strip("[]").strip())
            script.scenes.append(current)
            continue

        # A line that is entirely bracketed is direction, never speech.
        if line.startswith("[") and line.endswith("]"):
            body = line[1:-1]
            scene = ensure_scene()
            if (m := _VISUALS.match(body)) is not None:
                scene.visuals.append(Visual.parse(m.group(1)))
            else:
                scene.direction.append(body.strip())
            continue

        # Otherwise strip any inline direction out before reading it as speech,
        # so a bracketed aside mid-sentence is never voiced.
        inline = _BRACKET.findall(line)
        # Collapse the gap the removed direction leaves behind, or the
        # voice stumbles over the pause and captions inherit the ragged
        # spacing.
        spoken_part = " ".join(_BRACKET.sub(" ", line).split())
        scene = ensure_scene()

        for chunk in inline:
            if (m := _VISUALS.match(chunk)) is not None:
                scene.visuals.append(Visual.parse(m.group(1)))
            elif chunk.strip():
                scene.direction.append(chunk.strip())

        if not spoken_part:
            continue

        if (m := _SPOKEN.match(spoken_part)) is not None:
            scene.spoken.append(Spoken(speaker=m.group(1).strip(), text=m.group(2).strip()))
        else:
            scene.spoken.append(Spoken(speaker="Narrator", text=spoken_part))
            script.warnings.append(
                f"Scene {scene.index}: a line had no speaker and was given to the "
                f"Narrator - {spoken_part[:48]}..."
            )

    if not script.scenes:
        script.warnings.append("No scenes found. Is the script empty?")
    for scene in script.scenes:
        if not scene.spoken:
            script.warnings.append(f"Scene {scene.index} has no spoken line; it will be silent.")
        if not scene.visuals:
            script.warnings.append(
                f"Scene {scene.index} has no [Visuals: ...]; a default staging will be used."
            )
    return script
