"""Compile OpenSCAD source into printable geometry and preview images.

OpenSCAD is the key that makes "describe a part, get an object" work: a 3D model
written as *code*. A language model is far better at emitting a parametric script
than at producing mesh geometry directly, and the script stays editable — "make
it 5mm longer" is a one-line change, not a regeneration.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

# Common install locations; OpenSCAD's installer does not add itself to PATH.
_CANDIDATES = [
    r"C:\Program Files\OpenSCAD\openscad.exe",
    r"C:\Program Files (x86)\OpenSCAD\openscad.exe",
    "/usr/bin/openscad",
    "/usr/local/bin/openscad",
    "/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD",
]


def find_openscad() -> str | None:
    if found := shutil.which("openscad"):
        return found
    for path in _CANDIDATES:
        if Path(path).exists():
            return path
    return None


@dataclass(slots=True)
class BuildResult:
    ok: bool
    output: Path | None
    log: str


def _run(argv: list[str], timeout: int) -> tuple[int, str]:
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, (proc.stderr or proc.stdout or "").strip()


def render_stl(scad_path: Path, stl_path: Path, timeout: int = 180) -> BuildResult:
    exe = find_openscad()
    if not exe:
        return BuildResult(False, None, "OpenSCAD is not installed")
    stl_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        code, log = _run([exe, "-o", str(stl_path), str(scad_path)], timeout)
    except subprocess.TimeoutExpired:
        return BuildResult(False, None, f"render timed out after {timeout}s")

    if code != 0 or not stl_path.exists():
        # OpenSCAD reports syntax and geometry errors on stderr; passing them
        # straight back lets the model repair its own script.
        return BuildResult(False, None, log[-1200:] or f"exit {code}")
    return BuildResult(True, stl_path, log[-400:])


def render_preview(scad_path: Path, png_path: Path, timeout: int = 120) -> BuildResult:
    """A picture of the part, so the model can check its own work."""
    exe = find_openscad()
    if not exe:
        return BuildResult(False, None, "OpenSCAD is not installed")
    png_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        code, log = _run(
            [
                exe,
                "-o", str(png_path),
                "--imgsize=800,600",
                "--colorscheme=Tomorrow Night",
                "--viewall",
                "--autocenter",
                str(scad_path),
            ],
            timeout,
        )
    except subprocess.TimeoutExpired:
        return BuildResult(False, None, f"preview timed out after {timeout}s")

    if code != 0 or not png_path.exists():
        return BuildResult(False, None, log[-800:] or f"exit {code}")
    return BuildResult(True, png_path, "")


def _tetra_volume(a, b, c) -> float:
    """Signed volume of the tetrahedron from the origin to one triangle."""
    return (
        a[0] * (b[1] * c[2] - b[2] * c[1])
        - a[1] * (b[0] * c[2] - b[2] * c[0])
        + a[2] * (b[0] * c[1] - b[1] * c[0])
    ) / 6.0


def estimate_volume_cm3(stl_path: Path) -> float | None:
    """Volume of an STL in cm³, by summing signed tetrahedra.

    Handles both STL flavours: OpenSCAD writes ASCII, most slicers write binary.
    Assuming binary silently returned None for every part OpenSCAD produced,
    which quietly dropped the weight estimate from every build.

    Good enough to answer "how much filament is this" without invoking a slicer,
    which is a heavy dependency for a number wanted approximately.
    """
    import struct

    try:
        data = stl_path.read_bytes()
        if len(data) < 84:
            return None

        # Binary STLs declare a triangle count that matches their length exactly.
        (count,) = struct.unpack("<I", data[80:84])
        if len(data) == 84 + count * 50:
            total = 0.0
            offset = 84
            for _ in range(count):
                v = struct.unpack("<12f", data[offset : offset + 48])
                total += _tetra_volume(v[3:6], v[6:9], v[9:12])
                offset += 50
            return abs(total) / 1000.0

        # Otherwise treat it as ASCII.
        text = data.decode("utf-8", errors="replace")
        if "facet" not in text:
            return None
        verts: list[tuple[float, float, float]] = []
        total = 0.0
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("vertex"):
                continue
            parts = line.split()
            if len(parts) < 4:
                continue
            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            if len(verts) == 3:
                total += _tetra_volume(*verts)
                verts.clear()
        return abs(total) / 1000.0 if total else None
    except Exception:  # noqa: BLE001
        return None


def estimate_filament_grams(volume_cm3: float, density: float = 1.24, infill: float = 0.2) -> float:
    """Rough print mass. PLA density 1.24 g/cm³.

    Solid volume overstates a real print badly, since prints are mostly hollow.
    Weighting shell against infill gets within a few grams, which is the
    precision the question actually deserves.
    """
    effective = volume_cm3 * (0.35 + 0.65 * infill)
    return round(effective * density, 1)
