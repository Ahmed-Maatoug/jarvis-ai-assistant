"""Mating features — the vocabulary that makes assembly solvable.

Inferring how two meshes fit together is a research problem: you get a bag of
triangles and have to guess intent. This module sidesteps it. A part declares
*where* it can be joined and *how* at the moment it is designed, while that
intent still exists. Claude already writes the OpenSCAD; writing four lines of
anchor alongside it is the same act, and it turns assembly from guesswork into
a constraint solve.

An anchor is a point, a direction, and a kind. Two anchors mate when their
kinds are complementary and their sizes agree — an M3 hole takes an M3 pin,
a face lands on a face. Nothing else is consulted.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

Vec3 = tuple[float, float, float]

# Which kinds join to which. Symmetric — stored one way, checked both.
_COMPLEMENTS: dict[str, str] = {
    "hole": "pin",
    "pin": "hole",
    "slot": "tab",
    "tab": "slot",
    "face": "face",
}

# Fit tolerance in mm. A 3mm pin in a 3.2mm hole is a clearance fit and very
# much intended; 3mm in 8mm is a different feature entirely.
SIZE_TOLERANCE_MM = 0.75


@dataclass(slots=True)
class Anchor:
    """One place a part can be joined, in that part's own coordinates."""

    name: str
    kind: str
    pos: Vec3
    normal: Vec3
    size: float = 0.0

    def __post_init__(self) -> None:
        if self.kind not in _COMPLEMENTS:
            raise ValueError(
                f"unknown anchor kind {self.kind!r}; expected one of {sorted(_COMPLEMENTS)}"
            )
        self.pos = tuple(float(v) for v in self.pos)  # type: ignore[assignment]
        self.normal = normalize(tuple(float(v) for v in self.normal))  # type: ignore[assignment]
        self.size = float(self.size)


def normalize(v: Vec3) -> Vec3:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length < 1e-9:
        # A zero normal has no orientation to offer; treat it as +Z rather than
        # dividing by zero and poisoning every downstream transform with NaN.
        return (0.0, 0.0, 1.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def compatible(a: Anchor, b: Anchor) -> bool:
    """Can these two anchors be joined?"""
    if _COMPLEMENTS.get(a.kind) != b.kind:
        return False
    # Faces mate regardless of extent — a small plate seats on a large one.
    if a.kind == "face" and b.kind == "face":
        return True
    return abs(a.size - b.size) <= SIZE_TOLERANCE_MM


def fit_score(a: Anchor, b: Anchor) -> float:
    """Lower is a better fit. Used to pick between several legal pairings.

    Exact size matches win over merely-tolerable ones, so a 3mm pin prefers the
    3mm hole over the 3.5mm one when both are on offer.
    """
    return abs(a.size - b.size)


def load_anchors(meta_path: Path) -> list[Anchor]:
    """Read anchors out of a part's sidecar JSON, tolerating parts without any."""
    if not meta_path.exists():
        return []
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    out: list[Anchor] = []
    for raw in meta.get("anchors", []) or []:
        try:
            out.append(
                Anchor(
                    name=str(raw["name"]),
                    kind=str(raw["kind"]),
                    pos=tuple(raw["pos"]),
                    normal=tuple(raw["normal"]),
                    size=float(raw.get("size", 0.0)),
                )
            )
        except (KeyError, TypeError, ValueError):
            # One malformed anchor shouldn't cost you the whole part.
            continue
    return out


def save_anchors(meta_path: Path, anchors: list[Anchor]) -> None:
    """Merge anchors into a part's existing metadata without clobbering it."""
    meta: dict = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            meta = {}
    meta["anchors"] = [asdict(a) for a in anchors]
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
