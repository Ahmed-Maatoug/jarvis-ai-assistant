"""Direction: continuity, casting, framing and cuts.

The first pipeline staged every scene from scratch, and that is what made it
look wrong. A figure that is re-placed at each cut teleports; one that keeps
its position, facing and stance across a cut reads as the same character in a
continuing film. Continuity is not polish, it is the difference between a
sequence of clips and a scene.

So this owns state across the whole production rather than per shot:

  who is on stage      - speakers become figures, and a two-hander stages two
  where they stand     - carried across cuts, adjusted, never reset
  which way they face  - toward whoever is speaking
  how close we are     - wide, medium or close, varied so the cutting has rhythm
  how we get there     - a cut, or a short dissolve

Framing varies deliberately. Real stickman films cut constantly, and holding
one wide shot for ten minutes is the single most tiring thing a video can do.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .render import Prop
from .rig import POSES, TALKING_GESTURES, Pose, alive, blend, cycle, ease_in_out, talking
from .script import Scene

# How close the camera sits, as a figure scale and a vertical anchor.
SHOTS: dict[str, tuple[float, float]] = {
    "wide": (1.35, 0.66),
    "medium": (2.05, 0.60),
    "close": (3.10, 0.46),
}

# Where figures stand, as a fraction of frame width. Two speakers face each
# other across the centre rather than both drifting to the middle.
SOLO_X = 0.50
DUO_X = (0.34, 0.66)


@dataclass(slots=True)
class Figure:
    """One character, persisting for the whole film."""

    name: str
    x: float = SOLO_X
    facing: int = 1              # 1 faces right, -1 faces left
    stance: str = "idle"
    speaking: bool = False

    def toward(self, other_x: float) -> None:
        self.facing = 1 if other_x >= self.x else -1


@dataclass(slots=True)
class Shot:
    """One beat of one scene, fully directed."""

    seconds: float
    framing: str = "medium"
    theme: str = "night"
    props: list[Prop] = field(default_factory=list)
    zoom_from: float = 1.0
    zoom_to: float = 1.0
    pan: float = 0.0
    move: float = 0.0            # how far the acting figure travels, in frame widths
    stance: str = "talk"
    speaker: str = ""
    on_screen_text: str = ""
    dissolve_in: float = 0.0     # seconds of dissolve from the previous shot


# Framing is cycled rather than chosen at random, so the rhythm is stable
# between renders of the same script and never repeats three of a kind.
_RHYTHM = ("medium", "wide", "close", "medium", "wide", "medium", "close", "wide")


def _pick_framing(index: int, stance: str, has_text: bool) -> str:
    """Choose a shot size.

    Movement wants room and on-screen text wants space, so both pull wider;
    otherwise follow the rhythm so successive shots differ.
    """
    if stance in ("walk", "run"):
        return "wide"
    if has_text:
        return "medium"
    return _RHYTHM[index % len(_RHYTHM)]


@dataclass(slots=True)
class Production:
    """Everything that has to survive a cut."""

    figures: dict[str, Figure] = field(default_factory=dict)
    theme: str = "night"
    shot_index: int = 0

    def cast(self, speakers: list[str]) -> list[Figure]:
        """Get or create the figures for these speakers, and place them.

        Positions are only assigned when a figure first appears or when the
        number on stage changes — otherwise they are left exactly where the
        previous scene left them, which is the whole point.
        """
        wanted = [s for s in speakers if s.lower() != "narrator"] or speakers[:1]
        fresh = [s for s in wanted if s not in self.figures]

        for name in fresh:
            self.figures[name] = Figure(name=name)

        on_stage = [self.figures[s] for s in wanted]
        if len(on_stage) == 2:
            # Two speakers: place them apart, once, then leave them alone.
            if any(f.name in fresh for f in on_stage):
                on_stage[0].x, on_stage[1].x = DUO_X
            on_stage[0].toward(on_stage[1].x)
            on_stage[1].toward(on_stage[0].x)
        elif len(on_stage) == 1 and on_stage[0].name in fresh:
            on_stage[0].x = SOLO_X
        return on_stage


def direct(scene: Scene, seconds: float, production: Production,
           stage_fn) -> list[Shot]:
    """Turn one scene into directed shots.

    `stage_fn` maps a written beat to a theme, stance and props — the keyword
    layer. This adds everything that keyword matching cannot know: how long a
    shot runs, how close it sits, who is acting in it, and whether the cut into
    it is hard or dissolved.
    """
    beats = scene.beats or ["a plain stage"]
    per_beat = max(1.1, seconds / len(beats))

    speakers = [line.speaker for line in scene.spoken] or ["Narrator"]
    on_stage = production.cast(speakers)
    acting = next((f for f in on_stage if f.name == speakers[0]), on_stage[0] if on_stage else None)

    shots: list[Shot] = []
    previous_theme = production.theme

    for i, beat in enumerate(beats):
        staged = stage_fn(beat, None)
        production.theme = staged.theme

        # Most written beats name no action, so a keyword-only pipeline holds
        # one talking pose for the whole film. When nothing specific is asked
        # for, rotate through the speaking gestures instead — varied delivery
        # is what a narrator actually looks like.
        if staged.pose == "talk":
            staged.pose = TALKING_GESTURES[production.shot_index % len(TALKING_GESTURES)]

        framing = _pick_framing(production.shot_index, staged.pose,
                                bool(scene.on_screen_text) and i == 0)
        production.shot_index += 1

        # A dissolve only where the world actually changes; a cut inside one
        # location is sharper and reads as intentional.
        dissolve = 0.35 if (i == 0 and staged.theme != previous_theme) else 0.0

        shots.append(Shot(
            seconds=per_beat,
            framing=framing,
            theme=staged.theme,
            props=staged.props,
            zoom_from=staged.zoom_from,
            zoom_to=staged.zoom_to,
            pan=staged.pan,
            move=0.26 if staged.pose in ("walk", "run") else 0.0,
            stance=staged.pose,
            speaker=speakers[min(i, len(speakers) - 1)],
            on_screen_text=scene.on_screen_text if i == 0 else "",
            dissolve_in=dissolve,
        ))

    if acting is not None:
        acting.stance = shots[-1].stance
        # Travel is committed to the figure's position, so the next scene
        # starts where this one ended instead of snapping back to centre.
        travelled = sum(s.move for s in shots)
        if travelled:
            acting.x = min(0.78, max(0.22, acting.x + travelled * acting.facing))
    return shots


def pose_for(shot: Shot, figure: Figure, t: float, loudness: float) -> Pose:
    """The pose of one figure partway through a shot."""
    if not figure.speaking and shot.stance not in ("walk", "run"):
        # A listener should not be gesturing as though they were talking.
        # A listener stands and attends rather than gesturing.
        return alive(POSES["listen"], t, energy=0.55)

    if shot.stance == "walk":
        pose = cycle(POSES["walk_a"], POSES["walk_b"], t * 3.1)
    elif shot.stance == "run":
        pose = cycle(POSES["run_a"], POSES["run_b"], t * 4.8)
    else:
        target = POSES.get(shot.stance, POSES["talk"])
        pose = blend(POSES["idle"], target, min(1.0, t / 0.5))

    pose = alive(pose, t, energy=1.0)
    if figure.speaking and shot.stance not in ("walk", "run", "jump", "fall"):
        pose = talking(pose, t, loudness)
    return pose


def placement(shot: Shot, figure: Figure, progress: float) -> tuple[float, float, float]:
    """Where a figure sits on screen: x fraction, y fraction, scale."""
    scale, y = SHOTS.get(shot.framing, SHOTS["medium"])
    x = figure.x
    if shot.move:
        x += shot.move * ease_in_out(progress) * figure.facing
    # A little drift keeps a standing figure from looking pinned to the pixel.
    x += math.sin(progress * 2.2 + figure.x * 9.0) * 0.004
    return (min(0.86, max(0.14, x)), y, scale)
