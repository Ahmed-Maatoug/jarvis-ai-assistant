"""Whether a set of parts will actually go together.

auto_assemble either works or names what it could not attach, which is the
answer you want once the parts are right. While they are being designed it is
the wrong shape of feedback: it tells you the fourth part failed without
telling you that its hole is 5.2mm and the pin it was meant to take is 6mm.

This is the check to run while designing. It pairs every anchor against every
other, reports what mates, and — the useful half — reports what nearly mates
and why it does not. A 0.4mm mismatch and a wrong anchor kind read very
differently to whoever is fixing it.

Nothing here moves a part. It reads the declarations and does the arithmetic
that the solver would do, before there is a solver's worth of work to redo.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .anchors import SIZE_TOLERANCE_MM, _COMPLEMENTS as COMPLEMENT

DESIGNS = Path("data/designs")


@dataclass(slots=True)
class Pairing:
    part_a: str
    anchor_a: str
    part_b: str
    anchor_b: str
    size_a: float
    size_b: float

    @property
    def gap(self) -> float:
        return abs(self.size_a - self.size_b)


@dataclass(slots=True)
class Fit:
    mates: list[Pairing] = field(default_factory=list)
    near: list[Pairing] = field(default_factory=list)
    unattached: list[str] = field(default_factory=list)
    no_anchors: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.mates) and not self.unattached and not self.no_anchors


def load(part: str) -> list[dict] | None:
    """A part's declared anchors, or nothing if it was never built."""
    meta = DESIGNS / f"{part}.json"
    if not meta.is_file():
        return None
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    anchors = data.get("anchors")
    return anchors if isinstance(anchors, list) else []


def check(parts: list[str], *, near_margin: float = 2.0) -> Fit:
    """Pair every anchor against every other and report what happens.

    `near_margin` is how far past the fit tolerance still counts as "nearly" —
    wide enough to catch a 5.2 against a 6, narrow enough that it does not
    claim a 3mm pin nearly fits a 20mm bore.
    """
    result = Fit()
    loaded: dict[str, list[dict]] = {}

    for part in parts:
        anchors = load(part)
        if anchors is None:
            result.missing.append(part)
        elif not anchors:
            result.no_anchors.append(part)
        else:
            loaded[part] = anchors

    attached: set[str] = set()
    names = list(loaded)
    for i, part_a in enumerate(names):
        for part_b in names[i + 1:]:
            for a in loaded[part_a]:
                for b in loaded[part_b]:
                    kind_a, kind_b = a.get("kind", ""), b.get("kind", "")
                    if COMPLEMENT.get(kind_a) != kind_b:
                        continue
                    size_a = float(a.get("size", 0))
                    size_b = float(b.get("size", 0))
                    pairing = Pairing(
                        part_a, str(a.get("name", "?")),
                        part_b, str(b.get("name", "?")),
                        size_a, size_b,
                    )
                    if pairing.gap <= SIZE_TOLERANCE_MM:
                        result.mates.append(pairing)
                        attached.update({part_a, part_b})
                    elif pairing.gap <= SIZE_TOLERANCE_MM + near_margin:
                        result.near.append(pairing)

    result.unattached = [p for p in loaded if p not in attached]
    return result


def render(result: Fit) -> str:
    lines: list[str] = []

    if result.mates:
        lines.append(f"{len(result.mates)} joint(s) will close:")
        for m in result.mates:
            lines.append(
                f"  {m.part_a}.{m.anchor_a} -> {m.part_b}.{m.anchor_b}   {m.size_a:g}mm"
            )
    else:
        lines.append("No two anchors mate. Nothing would hold together.")

    if result.near:
        lines.append("")
        lines.append("Nearly, but the sizes disagree:")
        for n in result.near:
            lines.append(
                f"  {n.part_a}.{n.anchor_a} ({n.size_a:g}mm) vs "
                f"{n.part_b}.{n.anchor_b} ({n.size_b:g}mm) — {n.gap:.1f}mm out"
            )

    if result.unattached:
        lines.append("")
        lines.append(
            "Declared anchors but nothing to mate with: " + ", ".join(result.unattached)
        )
        lines.append(
            "  Either the sizes are wrong, or the complementary anchor is missing "
            "from the part it should join."
        )

    if result.no_anchors:
        lines.append("")
        lines.append("Built but no anchors declared: " + ", ".join(result.no_anchors))
        lines.append("  Rebuild with anchors, or these cannot take part.")

    if result.missing:
        lines.append("")
        lines.append("Not built at all: " + ", ".join(result.missing))

    lines.append("")
    lines.append(
        "Ready to assemble." if result.ok
        else "Not ready — fix the above, then assemble."
    )
    return "\n".join(lines)
