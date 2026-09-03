"""Whether a part will actually print, and which way up it should go.

A model can be geometrically perfect and still fail on the bed. The usual
reason is an overhang: plastic extruded into thin air droops, and past about
45 degrees from vertical it stops being a surface and starts being a mess.
The fix is almost never to change the part — it is to turn it over.

Orientation is a genuinely consequential choice that a slicer will not make for
you. The same cuff printed on its side needs scaffolding through the middle and
printed on its end needs none, and the difference is a failed print at three in
the morning versus one that works. That decision is computable from the mesh:
every triangle knows which way it faces.

Layer adhesion matters too and is not computable here. A printed part is
noticeably weaker across the layer lines than along them, so the strongest
orientation and the easiest one are often different. Where that trade exists it
is worth saying out loud rather than silently optimising for the easy one.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

#: Steeper than this from vertical and the extruder is printing into air.
#: Forty-five is the number every slicer defaults to, for the same reason.
OVERHANG_DEGREES = 45.0

#: A face within this of dead flat counts as something that could sit on the
#: bed. Not exactly zero: meshes from curved surfaces are faceted, so the
#: bottom of a cylinder is several triangles at very slightly different angles.
FLAT_DEGREES = 5.0

#: Below this much contact the part is likely to come loose mid-print. In mm².
#: Roughly a 12mm square, which is about where a small part starts needing a
#: brim to stay put.
MIN_BED_MM2 = 150.0

#: The six ways to stand a part on an axis-aligned face, as the direction that
#: ends up pointing at the ceiling. Arbitrary rotations would print better
#: sometimes, but a suggestion nobody can carry out is not advice.
ORIENTATIONS: tuple[tuple[str, tuple[float, float, float]], ...] = (
    ("as modelled", (0.0, 0.0, 1.0)),
    ("upside down", (0.0, 0.0, -1.0)),
    ("on its front", (0.0, 1.0, 0.0)),
    ("on its back", (0.0, -1.0, 0.0)),
    ("on its left side", (1.0, 0.0, 0.0)),
    ("on its right side", (-1.0, 0.0, 0.0)),
)


@dataclass(slots=True)
class Standing:
    """How a part behaves printed one particular way up."""

    name: str
    up: tuple[float, float, float]
    #: Area that would need scaffolding under it, in mm².
    overhang_mm2: float = 0.0
    #: Area lying flat on the bed, in mm².
    bed_mm2: float = 0.0
    #: How tall it stands. Taller is slower and more likely to topple.
    height_mm: float = 0.0

    @property
    def sticks_down(self) -> bool:
        return self.bed_mm2 >= MIN_BED_MM2

    def score(self) -> float:
        """Lower is better.

        Overhang dominates, because supports are the thing that ruins a print
        and they leave scars where they are removed. Height is a mild tiebreak
        — a tall thin part is slower and easier to knock over — and a part with
        nothing flat underneath is penalised heavily whatever else it has.
        """
        penalty = self.overhang_mm2 + self.height_mm * 2.0
        if not self.sticks_down:
            penalty += 10_000.0
        return penalty


@dataclass(slots=True)
class Advice:
    best: Standing | None = None
    current: Standing | None = None
    options: list[Standing] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def text(self) -> str:
        if self.best is None or self.current is None:
            return ""
        lines: list[str] = []
        keep = self.best.name == self.current.name

        # Overhang is not the only reason to turn a part over. A shape can need
        # no support at all and still be a bad idea standing up, because it is
        # tall on a tiny footprint -- which is how it comes off the bed halfway
        # through. Answering "no supports needed" and stopping hid exactly that.
        if keep and self.current.overhang_mm2 < 1.0:
            lines.append("Prints as modelled with no supports.")
        elif keep:
            lines.append(
                f"Best printed as modelled, though {self.current.overhang_mm2:.0f}mm² "
                "still needs support."
            )
        elif self.best.overhang_mm2 < self.current.overhang_mm2:
            saved = self.current.overhang_mm2 - self.best.overhang_mm2
            lines.append(
                f"Print it {self.best.name}: {self.best.overhang_mm2:.0f}mm² needs "
                f"support that way against {self.current.overhang_mm2:.0f}mm² as "
                f"modelled, so {saved:.0f}mm² less scaffolding."
            )
        else:
            lines.append(
                f"Print it {self.best.name}. Neither way needs much support, but "
                f"that way it stands {self.best.height_mm:.0f}mm on "
                f"{self.best.bed_mm2:.0f}mm² of bed rather than "
                f"{self.current.height_mm:.0f}mm on {self.current.bed_mm2:.0f}mm²."
            )

        if not self.current.sticks_down and keep:
            lines.append(
                f"Only {self.current.bed_mm2:.0f}mm² touches the bed — add a brim "
                "or it will come loose."
            )
        elif not self.best.sticks_down:
            lines.append(
                f"Even so only {self.best.bed_mm2:.0f}mm² touches the bed — add a "
                "brim or it will come loose."
            )
        lines.extend(self.notes)
        return "\n".join(lines)


def _face_normal(a, b, c) -> tuple[float, float, float, float]:
    """Unit normal and area of a triangle, in one pass.

    Both come from the same cross product, and computing them separately means
    doing the expensive part twice for every triangle in the mesh.
    """
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-12:
        return 0.0, 0.0, 0.0, 0.0
    return nx / length, ny / length, nz / length, length / 2.0


def assess(triangles, up: tuple[float, float, float], name: str) -> Standing:
    """How much of this mesh overhangs, printed with `up` pointing upward."""
    stand = Standing(name=name, up=up)
    overhang_cos = math.cos(math.radians(90.0 - OVERHANG_DEGREES))
    flat_cos = math.cos(math.radians(FLAT_DEGREES))

    lo = float("inf")
    hi = float("-inf")

    for a, b, c in triangles:
        nx, ny, nz, area = _face_normal(a, b, c)
        if area <= 0.0:
            continue

        # How much the face points at the floor. 1.0 is dead flat underneath.
        facing_down = -(nx * up[0] + ny * up[1] + nz * up[2])

        if facing_down >= flat_cos:
            stand.bed_mm2 += area
        elif facing_down > overhang_cos:
            # Pointing downward, but not flat enough to rest on anything --
            # this is the plastic that would be extruded into air.
            stand.overhang_mm2 += area

        for point in (a, b, c):
            along = point[0] * up[0] + point[1] * up[1] + point[2] * up[2]
            lo = min(lo, along)
            hi = max(hi, along)

    stand.height_mm = (hi - lo) if hi > lo else 0.0
    return stand


def advise(stl_path: Path) -> Advice:
    """Which way up to print this, and what it costs either way."""
    from .inspect import read_mesh

    mesh = read_mesh(Path(stl_path), keep_triangles=True)
    if mesh is None or not mesh.faces:
        return Advice()

    options = [assess(mesh.faces, up, name) for name, up in ORIENTATIONS]
    current = options[0]
    best = min(options, key=lambda s: s.score())

    advice = Advice(best=best, current=current, options=options)

    if best.height_mm > 150:
        advice.notes.append(
            f"It stands {best.height_mm:.0f}mm tall that way, which is slow and "
            "easy to knock over -- worth checking it fits your printer."
        )
    # Worth saying rather than silently optimising: the easiest orientation and
    # the strongest one are frequently not the same.
    if best.name != current.name and best.overhang_mm2 < current.overhang_mm2:
        advice.notes.append(
            "Layer lines run across the print, so it is weakest in the "
            "direction it was stacked -- if this part carries a load, check "
            "that the easy orientation is also the strong one."
        )
    return advice
