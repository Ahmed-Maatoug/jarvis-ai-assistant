"""The auto-mate solver: turn a pile of parts into one positioned assembly.

The problem reduces to a graph. Each part is a node; each legal anchor pairing
is an edge. Placing the assembly means choosing a spanning tree from a base part
and, for every edge taken, computing the rigid transform that brings the child's
anchor onto the parent's.

Growing outward from a base rather than solving all constraints at once is a
deliberate simplification. A general constraint solver can over-constrain and
fail with nothing to show; a spanning tree always produces a placement, and any
part it could not attach is reported by name instead of silently vanishing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .anchors import Anchor, Vec3, compatible, fit_score, normalize

Mat3 = tuple[Vec3, Vec3, Vec3]

IDENTITY: Mat3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def mat_mul(a: Mat3, b: Mat3) -> Mat3:
    return tuple(  # type: ignore[return-value]
        tuple(sum(a[r][k] * b[k][c] for k in range(3)) for c in range(3))
        for r in range(3)
    )


def mat_apply(m: Mat3, v: Vec3) -> Vec3:
    return (
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    )


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _any_perpendicular(v: Vec3) -> Vec3:
    """Some unit vector at right angles to v. Which one does not matter."""
    # Cross with whichever axis v leans on least, so the product is never near
    # zero and the normalize that follows stays well conditioned.
    axis = (1.0, 0.0, 0.0) if abs(v[0]) < 0.9 else (0.0, 1.0, 0.0)
    return normalize(_cross(v, axis))


def rotation_between(u: Vec3, v: Vec3) -> Mat3:
    """Rotation taking unit vector u onto unit vector v (Rodrigues)."""
    u, v = normalize(u), normalize(v)
    c = max(-1.0, min(1.0, _dot(u, v)))

    if c > 1.0 - 1e-9:
        return IDENTITY
    if c < -1.0 + 1e-9:
        # Antiparallel: Rodrigues degenerates because the cross product
        # vanishes. A half turn about any perpendicular axis is the answer.
        k = _any_perpendicular(u)
        return _rodrigues(k, math.pi)

    axis = normalize(_cross(u, v))
    return _rodrigues(axis, math.acos(c))


def _rodrigues(k: Vec3, theta: float) -> Mat3:
    s, c = math.sin(theta), math.cos(theta)
    t = 1.0 - c
    x, y, z = k
    return (
        (t * x * x + c, t * x * y - s * z, t * x * z + s * y),
        (t * x * y + s * z, t * y * y + c, t * y * z - s * x),
        (t * x * z - s * y, t * y * z + s * x, t * z * z + c),
    )


@dataclass(slots=True)
class Placement:
    """Where one part ended up, and why."""

    part: str
    rot: Mat3 = IDENTITY
    pos: Vec3 = (0.0, 0.0, 0.0)
    mated_to: str | None = None
    via: str | None = None          # "child_anchor -> parent_anchor"
    mate_axis: Vec3 = (0.0, 0.0, 1.0)  # world direction to explode along


@dataclass(slots=True)
class Assembly:
    placements: list[Placement] = field(default_factory=list)
    unplaced: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def mate_transform(
    child: Anchor, parent: Anchor, parent_rot: Mat3, parent_pos: Vec3
) -> tuple[Mat3, Vec3, Vec3]:
    """Rigid transform seating `child`'s anchor into `parent`'s.

    Two conditions define it. The normals must oppose — mating faces point into
    each other, not the same way — and the anchor points must coincide. The
    first fixes rotation, the second then fixes translation outright.
    """
    parent_normal_world = mat_apply(parent_rot, parent.normal)
    parent_point_world = _add(mat_apply(parent_rot, parent.pos), parent_pos)

    target = _neg(parent_normal_world)
    rot = rotation_between(child.normal, target)
    pos = _sub(parent_point_world, mat_apply(rot, child.pos))
    return rot, pos, parent_normal_world


def _add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _neg(a: Vec3) -> Vec3:
    return (-a[0], -a[1], -a[2])


def solve(parts: dict[str, list[Anchor]], base: str | None = None) -> Assembly:
    """Position every part relative to a base part.

    `parts` maps part name to its anchors. Returns placements in assembly order:
    the order the tree was grown is also the order a human can physically build
    it, because a part is only ever attached to something already placed.
    """
    result = Assembly()
    if not parts:
        result.notes.append("no parts given")
        return result

    # The best base is the most connected part — it minimises tree depth, and
    # depth is where small angular errors compound. Ties go to whichever part
    # was named first, since "assemble the plate and the post" means the plate
    # is what you start with; breaking ties alphabetically produced backwards
    # instructions like "start with the post, attach the plate to it".
    if base not in parts:
        base = max(parts, key=lambda n: len(parts[n]))
    result.placements.append(Placement(part=base))

    placed: dict[str, Placement] = {base: result.placements[0]}
    remaining = {n: list(a) for n, a in parts.items() if n != base}
    used: set[tuple[str, str]] = set()

    while remaining:
        best: tuple[float, str, Anchor, str, Anchor] | None = None

        for child_name, child_anchors in remaining.items():
            for ca in child_anchors:
                if (child_name, ca.name) in used:
                    continue
                for parent_name, placement in placed.items():
                    for pa in parts[parent_name]:
                        if (parent_name, pa.name) in used:
                            continue
                        if not compatible(ca, pa):
                            continue
                        score = fit_score(ca, pa)
                        if best is None or score < best[0]:
                            best = (score, child_name, ca, parent_name, pa)

        if best is None:
            # Nothing left can legally attach. Say so by name rather than
            # dropping the parts, so the gap is diagnosable.
            result.unplaced.extend(sorted(remaining))
            result.notes.append(
                "no compatible anchors remained for: " + ", ".join(sorted(remaining))
            )
            break

        _, child_name, ca, parent_name, pa = best
        parent = placed[parent_name]
        rot, pos, axis = mate_transform(ca, pa, parent.rot, parent.pos)

        placement = Placement(
            part=child_name,
            rot=rot,
            pos=pos,
            mated_to=parent_name,
            via=f"{ca.name} -> {pa.name}",
            mate_axis=axis,
        )
        result.placements.append(placement)
        placed[child_name] = placement
        used.add((child_name, ca.name))
        used.add((parent_name, pa.name))
        del remaining[child_name]

    return result
