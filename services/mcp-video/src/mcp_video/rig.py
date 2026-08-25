"""The stick figure rig: joints, poses, and the motion between them.

Smoothness is not a rendering problem, it is an interpolation problem. A figure
that snaps between drawings looks like a flipbook however many frames per
second you give it; one that eases between poses and carries a little residual
motion reads as alive at thirty.

So a pose here is a set of joint angles, never a drawing. Everything in
between is computed: eased blends between poses, plus continuous secondary
motion — breathing, weight shift, head bob — layered on top and never
switched off. That layer is what stops a held pose looking like a freeze frame,
and it is the single biggest difference between procedural animation that
reads as animation and procedural animation that reads as a puppet.

Angles are degrees, measured clockwise from straight down, because that is how
a limb hangs at rest and it makes a neutral pose all zeros.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

# Segment lengths, in rig units. One unit is scaled to pixels at draw time, so
# a figure is the same proportions at any size.
UPPER_ARM = 34.0
FOREARM = 32.0
THIGH = 42.0
SHIN = 40.0
SPINE = 58.0
NECK = 14.0
HEAD_R = 20.0
SHOULDER_W = 22.0
HIP_W = 16.0


@dataclass(frozen=True, slots=True)
class Pose:
    """One instant of the figure, as joint angles in degrees.

    Positive angles swing a limb toward the figure's left (screen right at
    default facing), so mirrored poses are a sign flip rather than a rewrite.
    """

    name: str = "idle"

    lean: float = 0.0            # torso off vertical
    head: float = 0.0            # head relative to the neck

    l_shoulder: float = 8.0
    l_elbow: float = -10.0
    r_shoulder: float = -8.0
    r_elbow: float = 10.0

    l_hip: float = 4.0
    l_knee: float = 2.0
    r_hip: float = -4.0
    r_knee: float = 2.0

    # Whole-figure offsets, for jumps, crouches and staggers.
    lift: float = 0.0
    crouch: float = 0.0

    def mirrored(self) -> "Pose":
        return replace(
            self,
            lean=-self.lean, head=-self.head,
            l_shoulder=self.r_shoulder, r_shoulder=self.l_shoulder,
            l_elbow=self.r_elbow, r_elbow=self.l_elbow,
            l_hip=self.r_hip, r_hip=self.l_hip,
            l_knee=self.r_knee, r_knee=self.l_knee,
        )


# A small library of readable poses. Deliberately exaggerated: a stick figure
# has no face and no clothes, so silhouette is the only thing carrying meaning,
# and a timid gesture reads as no gesture at all.
POSES: dict[str, Pose] = {
    # Elbow angles take the OPPOSITE sign to their shoulder. Angles compound
    # down a limb, so a same-sign elbow does not bend the arm — it splays it
    # further out and down, which is why the first version's arms read as
    # broken sticks rather than limbs. Opposite signs fold the forearm back
    # toward the body, which is what an arm actually does.
    "idle": Pose("idle", l_shoulder=9, l_elbow=-14, r_shoulder=-9, r_elbow=14),
    "talk": Pose("talk", l_shoulder=30, l_elbow=-58, r_shoulder=-22, r_elbow=44, head=-3),
    "talk_open": Pose("talk_open", l_shoulder=46, l_elbow=-34, r_shoulder=-40, r_elbow=30, head=-2),
    "talk_low": Pose("talk_low", l_shoulder=18, l_elbow=-40, r_shoulder=-14, r_elbow=32, head=2),
    "point": Pose("point", r_shoulder=-88, r_elbow=10, l_shoulder=14, l_elbow=-22, lean=4),
    "present": Pose("present", r_shoulder=-62, r_elbow=28, l_shoulder=40, l_elbow=-30, head=-4),
    "wave": Pose("wave", r_shoulder=-134, r_elbow=30, l_shoulder=12, l_elbow=-18, head=-6),
    "think": Pose("think", r_shoulder=-40, r_elbow=118, l_shoulder=18, l_elbow=-44, head=10, lean=-5),
    "cheer": Pose("cheer", l_shoulder=150, l_elbow=-22, r_shoulder=-150, r_elbow=22, head=-10, lift=4),
    "shrug": Pose("shrug", l_shoulder=56, l_elbow=-72, r_shoulder=-56, r_elbow=72, head=6),
    "listen": Pose("listen", l_shoulder=14, l_elbow=-30, r_shoulder=-12, r_elbow=26, head=4),
    "arms_crossed": Pose("arms_crossed", l_shoulder=44, l_elbow=-104, r_shoulder=-44,
                         r_elbow=104, head=2),
    # Arms swing less than legs and keep an outward elbow bend, so the forward
    # arm never passes through the torso.
    "walk_a": Pose("walk_a", l_shoulder=24, l_elbow=-26, r_shoulder=-18, r_elbow=26,
                   l_hip=-30, l_knee=10, r_hip=30, r_knee=32, lean=5),
    "walk_b": Pose("walk_b", l_shoulder=-18, l_elbow=-26, r_shoulder=24, r_elbow=26,
                   l_hip=30, l_knee=32, r_hip=-30, r_knee=10, lean=5),
    "run_a": Pose("run_a", l_shoulder=52, l_elbow=-78, r_shoulder=-40, r_elbow=78,
                  l_hip=-52, l_knee=22, r_hip=48, r_knee=86, lean=16, lift=3),
    "run_b": Pose("run_b", l_shoulder=-40, l_elbow=-78, r_shoulder=52, r_elbow=78,
                  l_hip=48, l_knee=86, r_hip=-52, r_knee=22, lean=16, lift=3),
    "jump": Pose("jump", l_shoulder=138, l_elbow=-28, r_shoulder=-138, r_elbow=28,
                 l_hip=-24, l_knee=64, r_hip=24, r_knee=64, lift=26),
    "crouch": Pose("crouch", l_hip=-46, l_knee=96, r_hip=46, r_knee=96,
                   l_shoulder=32, l_elbow=-50, r_shoulder=-32, r_elbow=50, crouch=22, lean=12),
    "fall": Pose("fall", lean=64, l_shoulder=116, l_elbow=-44, r_shoulder=-126, r_elbow=56,
                 l_hip=-38, l_knee=48, r_hip=30, r_knee=24, head=-18),
}

# Gestures a narrator cycles through while speaking. One held pose for ten
# minutes is the thing that makes a talking figure look mechanical, and most
# written beats match no motion keyword at all, so this is what most of a real
# film actually uses.
TALKING_GESTURES = ("talk", "talk_open", "present", "talk_low", "point", "shrug", "think")


def ease_in_out(t: float) -> float:
    """Smoothstep. Motion that starts and stops gently reads as weight."""
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def ease_out_back(t: float, overshoot: float = 1.7) -> float:
    """Overshoots then settles — the snap a gesture needs to land."""
    t = max(0.0, min(1.0, t)) - 1.0
    return 1.0 + (overshoot + 1.0) * t ** 3 + overshoot * t ** 2


def blend(a: Pose, b: Pose, t: float, easing=ease_in_out) -> Pose:
    """Interpolate between two poses."""
    k = easing(t)

    def mix(x: float, y: float) -> float:
        return x + (y - x) * k

    return Pose(
        name=f"{a.name}->{b.name}",
        lean=mix(a.lean, b.lean), head=mix(a.head, b.head),
        l_shoulder=mix(a.l_shoulder, b.l_shoulder), l_elbow=mix(a.l_elbow, b.l_elbow),
        r_shoulder=mix(a.r_shoulder, b.r_shoulder), r_elbow=mix(a.r_elbow, b.r_elbow),
        l_hip=mix(a.l_hip, b.l_hip), l_knee=mix(a.l_knee, b.l_knee),
        r_hip=mix(a.r_hip, b.r_hip), r_knee=mix(a.r_knee, b.r_knee),
        lift=mix(a.lift, b.lift), crouch=mix(a.crouch, b.crouch),
    )


def cycle(a: Pose, b: Pose, phase: float) -> Pose:
    """A looping two-pose cycle, for walks and runs.

    Ping-pongs rather than wrapping, so the loop has no seam at the join —
    a wrap would snap from b back to a in a single frame.
    """
    t = phase % 2.0
    return blend(a, b, t if t <= 1.0 else 2.0 - t)


def alive(pose: Pose, t: float, energy: float = 1.0) -> Pose:
    """Layer continuous idle motion on top of any pose.

    Always applied, including mid-gesture. A figure holding a pose perfectly
    still is the thing that reads as a frozen drawing, and this is the cheapest
    fix for it by a wide margin. The frequencies are deliberately unrelated so
    the sum never visibly repeats.
    """
    breath = math.sin(t * 1.9) * 1.5 * energy
    sway = math.sin(t * 0.7) * 1.1 * energy
    bob = math.sin(t * 1.9 + 0.6) * 1.2 * energy

    return replace(
        pose,
        lean=pose.lean + sway,
        head=pose.head + math.sin(t * 1.3) * 1.8 * energy,
        l_shoulder=pose.l_shoulder + breath,
        r_shoulder=pose.r_shoulder - breath,
        lift=pose.lift + bob,
    )


def talking(pose: Pose, t: float, loudness: float) -> Pose:
    """Gesture amplitude driven by how loud the voiceover is right now.

    Tying motion to the audio rather than to a timer is what makes a figure
    look like it is saying the words instead of miming near them.
    """
    if loudness <= 0.01:
        return pose
    swing = loudness * 16.0
    return replace(
        pose,
        l_shoulder=pose.l_shoulder + math.sin(t * 9.0) * swing,
        l_elbow=pose.l_elbow + math.sin(t * 11.0) * swing * 0.8,
        r_shoulder=pose.r_shoulder - math.sin(t * 9.4) * swing,
        r_elbow=pose.r_elbow - math.sin(t * 10.6) * swing * 0.8,
        head=pose.head + math.sin(t * 8.0) * loudness * 3.5,
    )


Point = tuple[float, float]


@dataclass(slots=True)
class Skeleton:
    """Resolved joint positions in rig units, origin at the hips."""

    hip: Point
    neck: Point
    head: Point
    l_hand: Point
    r_hand: Point
    l_elbow: Point
    r_elbow: Point
    l_foot: Point
    r_foot: Point
    l_knee: Point
    r_knee: Point
    l_shoulder: Point
    r_shoulder: Point


def _limb(origin: Point, angle_deg: float, length: float) -> Point:
    """Extend from a joint. Zero degrees hangs straight down."""
    a = math.radians(angle_deg)
    return (origin[0] + math.sin(a) * length, origin[1] + math.cos(a) * length)


def solve(pose: Pose) -> Skeleton:
    """Turn joint angles into positions.

    Forward kinematics only: each joint hangs off its parent. Angles compound
    down a limb, so an elbow angle is relative to the upper arm rather than to
    the world, which is what makes a pose readable as numbers.
    """
    hip: Point = (0.0, pose.crouch - pose.lift)

    neck = _limb(hip, 180 + pose.lean, SPINE)
    head_base = _limb(neck, 180 + pose.lean + pose.head, NECK)
    head = _limb(head_base, 180 + pose.lean + pose.head, HEAD_R)

    across = math.radians(pose.lean)
    l_sh = (neck[0] + math.cos(across) * SHOULDER_W, neck[1] + math.sin(across) * SHOULDER_W)
    r_sh = (neck[0] - math.cos(across) * SHOULDER_W, neck[1] - math.sin(across) * SHOULDER_W)

    l_el = _limb(l_sh, pose.lean + pose.l_shoulder, UPPER_ARM)
    r_el = _limb(r_sh, pose.lean + pose.r_shoulder, UPPER_ARM)
    l_hand = _limb(l_el, pose.lean + pose.l_shoulder + pose.l_elbow, FOREARM)
    r_hand = _limb(r_el, pose.lean + pose.r_shoulder + pose.r_elbow, FOREARM)

    l_hip_p = (hip[0] + HIP_W / 2, hip[1])
    r_hip_p = (hip[0] - HIP_W / 2, hip[1])
    l_kn = _limb(l_hip_p, pose.l_hip, THIGH)
    r_kn = _limb(r_hip_p, pose.r_hip, THIGH)
    l_ft = _limb(l_kn, pose.l_hip + pose.l_knee, SHIN)
    r_ft = _limb(r_kn, pose.r_hip + pose.r_knee, SHIN)

    return Skeleton(
        hip=hip, neck=neck, head=head,
        l_shoulder=l_sh, r_shoulder=r_sh,
        l_elbow=l_el, r_elbow=r_el, l_hand=l_hand, r_hand=r_hand,
        l_knee=l_kn, r_knee=r_kn, l_foot=l_ft, r_foot=r_ft,
    )
