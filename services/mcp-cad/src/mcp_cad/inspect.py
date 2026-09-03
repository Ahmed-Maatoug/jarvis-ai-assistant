"""Checking that a part is actually the part that was asked for.

OpenSCAD does exactly what the script says, which is not the same as what the
script meant. A cut that spans the whole width instead of half of it deletes
the entire shell and compiles perfectly — the build succeeds, an STL appears,
and the only clue is that the volume came back at a tenth of what it should be.
That happened while demonstrating this pipeline, so it is not hypothetical.

Nothing here understands intent. What it can do is notice the shapes of being
wrong: geometry that is nearly all empty or nearly all solid, a mesh with holes
in it that no slicer will accept, walls too thin to print, a part larger than
the bed, and anchors floating outside the thing they are supposed to be on.

Every check is a warning rather than a refusal. A hollow-looking part is
occasionally exactly right, and a tool that will not build a legitimate shape
is worse than one that builds it with a note attached.
"""

from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

#: Below two perimeters at a 0.4mm nozzle, a wall is not reliably printable.
MIN_WALL_MM = 0.8

#: A typical hobby printer. Bigger than this is nearly always a units mistake
#: rather than an ambition.
BED_MM = 220.0

#: Volume as a fraction of the bounding box. Outside this range something has
#: usually gone wrong with a difference() in one direction or the other.
MOSTLY_EMPTY = 0.02
MOSTLY_SOLID = 0.995


@dataclass(slots=True)
class Mesh:
    triangles: int = 0
    volume_mm3: float = 0.0
    area_mm2: float = 0.0
    lo: tuple[float, float, float] = (0.0, 0.0, 0.0)
    hi: tuple[float, float, float] = (0.0, 0.0, 0.0)
    #: Edges used by only one triangle. A closed solid has none; anything else
    #: is a hole, and a slicer either refuses it or invents a repair.
    open_edges: int = 0
    #: The raw faces, kept only when asked for. Orientation advice re-examines
    #: every one from six directions, and re-reading the file six times to do
    #: that would be silly. Named apart from `triangles`, which is the count --
    #: two fields sharing a name silently leaves you with whichever was
    #: declared last.
    faces: list = field(default_factory=list)

    @property
    def size(self) -> tuple[float, float, float]:
        return (self.hi[0] - self.lo[0], self.hi[1] - self.lo[1], self.hi[2] - self.lo[2])

    @property
    def bbox_mm3(self) -> float:
        x, y, z = self.size
        return x * y * z

    @property
    def volume_cm3(self) -> float:
        return self.volume_mm3 / 1000.0

    @property
    def watertight(self) -> bool:
        return self.triangles > 0 and self.open_edges == 0

    @property
    def fill(self) -> float:
        """How much of its own bounding box the part occupies."""
        return self.volume_mm3 / self.bbox_mm3 if self.bbox_mm3 > 1e-9 else 0.0

    @property
    def mean_wall_mm(self) -> float:
        """Rough average thickness, from volume over surface area.

        For a thin shell the surface is counted twice — inside and out — so
        thickness is about 2V/A. Crude, but it reliably separates "a wall" from
        "a plane pretending to be one", which is the failure that wastes a
        print rather than a minute.
        """
        return (2.0 * self.volume_mm3 / self.area_mm2) if self.area_mm2 > 1e-9 else 0.0


def _tetra(a, b, c) -> float:
    return (
        a[0] * (b[1] * c[2] - b[2] * c[1])
        - a[1] * (b[0] * c[2] - b[2] * c[0])
        + a[2] * (b[0] * c[1] - b[1] * c[0])
    ) / 6.0


def _area(a, b, c) -> float:
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    return math.sqrt(cx * cx + cy * cy + cz * cz) / 2.0


def _key(v: tuple[float, float, float]) -> tuple[int, int, int]:
    """Quantise a vertex so shared corners actually compare equal.

    STL stores every triangle's corners independently as floats, so two
    triangles meeting along an edge rarely agree to the last bit. Comparing
    raw coordinates reports every edge as open and calls every solid broken.
    """
    return (round(v[0] * 1000), round(v[1] * 1000), round(v[2] * 1000))


def read_mesh(stl_path: Path, keep_triangles: bool = False) -> Mesh | None:
    """Everything worth knowing about an STL, in one pass.

    Both flavours: OpenSCAD writes ASCII, most other tools write binary.
    """
    try:
        data = Path(stl_path).read_bytes()
    except OSError:
        return None
    if len(data) < 84:
        return None

    triangles: list[tuple] = []
    try:
        (count,) = struct.unpack("<I", data[80:84])
        if len(data) == 84 + count * 50:
            offset = 84
            for _ in range(count):
                v = struct.unpack("<12f", data[offset : offset + 48])
                triangles.append((v[3:6], v[6:9], v[9:12]))
                offset += 50
        else:
            text = data.decode("utf-8", errors="replace")
            if "facet" not in text:
                return None
            corners: list[tuple[float, float, float]] = []
            for line in text.splitlines():
                line = line.strip()
                if not line.startswith("vertex"):
                    continue
                parts = line.split()
                if len(parts) < 4:
                    continue
                corners.append((float(parts[1]), float(parts[2]), float(parts[3])))
                if len(corners) == 3:
                    triangles.append(tuple(corners))
                    corners = []
    except (struct.error, ValueError, UnicodeDecodeError):
        return None

    if not triangles:
        return Mesh()

    mesh = Mesh(triangles=len(triangles))
    volume = area = 0.0
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    edges: dict[tuple, int] = {}

    for a, b, c in triangles:
        volume += _tetra(a, b, c)
        area += _area(a, b, c)
        for point in (a, b, c):
            for i in range(3):
                lo[i] = min(lo[i], point[i])
                hi[i] = max(hi[i], point[i])
        ka, kb, kc = _key(a), _key(b), _key(c)
        for u, v in ((ka, kb), (kb, kc), (kc, ka)):
            # Undirected: an edge is the same edge from either triangle.
            edges[(u, v) if u <= v else (v, u)] = edges.get((u, v) if u <= v else (v, u), 0) + 1

    mesh.volume_mm3 = abs(volume)
    mesh.area_mm2 = area
    mesh.lo = tuple(lo)
    mesh.hi = tuple(hi)
    mesh.open_edges = sum(1 for n in edges.values() if n != 2)
    if keep_triangles:
        mesh.faces = triangles
    return mesh


@dataclass(slots=True)
class Report:
    mesh: Mesh
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def text(self) -> str:
        if not self.problems and not self.notes:
            return ""
        lines = []
        for problem in self.problems:
            lines.append(f"  ! {problem}")
        for note in self.notes:
            lines.append(f"  - {note}")
        return "\n".join(lines)


def declared_size(scad: str) -> float:
    """The largest dimension the script names, in mm.

    Parts are written parametrically with their dimensions at the top, so the
    biggest of those is a decent statement of how big the thing is meant to be.
    Comparing it against what actually came out catches the failure that fill
    ratio cannot see: when a cut removes most of a part, the bounding box
    shrinks with it, and the surviving fragment looks perfectly reasonable on
    its own. A 62mm cuff reduced to its 10mm mounting boss is 78% solid.
    """
    biggest = 0.0
    for line in scad.splitlines():
        line = line.split("//")[0].strip()
        match = re.match(r"^([A-Za-z_]\w*)\s*=\s*(\d+(?:\.\d+)?)\s*;", line)
        if not match:
            continue
        # $fn and friends are rendering settings, not dimensions.
        if match.group(1).startswith("$"):
            continue
        biggest = max(biggest, float(match.group(2)))
    return biggest


def check(stl_path: Path, anchors: list[dict] | None = None, scad: str = "") -> Report:
    """Look at a built part and say what looks wrong with it."""
    mesh = read_mesh(stl_path)
    if mesh is None:
        return Report(Mesh(), problems=["the STL could not be read at all"])

    report = Report(mesh)

    if mesh.triangles == 0 or mesh.volume_mm3 < 1e-6:
        report.problems.append(
            "the part is empty — the script compiled but produced no solid, "
            "which usually means a difference() removed everything"
        )
        return report

    x, y, z = mesh.size

    if not mesh.watertight:
        report.problems.append(
            f"not watertight: {mesh.open_edges} open edge(s). A slicer will "
            "either refuse this or silently invent a repair"
        )

    fill = mesh.fill
    if fill < MOSTLY_EMPTY:
        report.problems.append(
            f"only {fill * 100:.1f}% of its own bounding box is solid — for a "
            f"{x:.0f}x{y:.0f}x{z:.0f}mm part that usually means a cut took away "
            "far more than intended"
        )
    elif fill > MOSTLY_SOLID and "difference" in scad:
        # Only worth saying when a cut was asked for. A part that is meant to
        # be a solid block is not a bug, and warning about it every time is how
        # a check gets ignored.
        report.notes.append(
            f"{fill * 100:.1f}% solid, so nothing was removed — check the "
            "difference() actually overlaps the shape it is cutting"
        )

    wall = mesh.mean_wall_mm
    if 0 < wall < MIN_WALL_MM:
        report.problems.append(
            f"average wall is about {wall:.2f}mm, below the {MIN_WALL_MM}mm a "
            "0.4mm nozzle can lay down reliably"
        )

    biggest = max(x, y, z)
    if biggest > BED_MM:
        report.notes.append(
            f"{biggest:.0f}mm on its longest axis, larger than a {BED_MM:.0f}mm "
            "bed — it will need splitting or scaling"
        )
    if biggest < 1.0:
        report.problems.append(
            f"the whole part is under {biggest:.2f}mm — dimensions are probably "
            "in the wrong units"
        )

    intended = declared_size(scad) if scad else 0.0
    if intended > 0 and biggest < intended * 0.6:
        report.problems.append(
            f"the part came out {biggest:.0f}mm at its longest, but the script "
            f"names dimensions up to {intended:.0f}mm — a cut has probably "
            "removed far more than intended"
        )

    for problem in _anchor_problems(mesh, anchors or []):
        report.problems.append(problem)

    return report


def _anchor_problems(mesh: Mesh, anchors: list[dict]) -> list[str]:
    """Anchors that are not on the part they belong to.

    An anchor is where another part gets attached. One floating outside the
    geometry still assembles — the solver has no way to know it is wrong — and
    produces a model with a part hanging in mid-air next to the thing it was
    meant to be bolted to.
    """
    found: list[str] = []
    # A little slack: an anchor properly sits on the surface, and rounding plus
    # a chamfer can put it just outside the box.
    slack = 1.0
    for anchor in anchors:
        position = anchor.get("pos")
        if not position or len(position) != 3:
            continue
        outside = [
            axis for axis, value in enumerate(position)
            if value < mesh.lo[axis] - slack or value > mesh.hi[axis] + slack
        ]
        if outside:
            axes = ", ".join("xyz"[a] for a in outside)
            found.append(
                f"anchor {anchor.get('name', '?')!r} at "
                f"({position[0]:.0f}, {position[1]:.0f}, {position[2]:.0f}) is "
                f"outside the part on {axes} — anything attached there will "
                "float beside it rather than join it"
            )
    return found
