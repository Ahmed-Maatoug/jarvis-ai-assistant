"""Standard hardware, generated rather than drawn.

An M3×12 socket cap screw is fully specified by its designation. So is a 608
bearing, an 8mm smooth rod, a 2020 extrusion. Nobody should have to model one
before Jarvis can put it in an assembly, and asking someone to is how "send to
assembly" comes back saying M3 bolts are not built yet.

So these are generated from their names: geometry from the standard, and — the
part that matters — the mating anchors that let the solver use them. A bolt is
a pin the diameter of its thread. A bearing is a hole its bore and a face its
outer race. Getting those right is what makes a bolt actually go through a
hole rather than sit beside it.

Dimensions follow ISO 4762 for socket cap screws and the common metric series
elsewhere. They are nominal: a real bolt has a tolerance, and an assembly that
only works at nominal was going to be tight anyway.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: Socket cap screw head sizes, ISO 4762. thread -> (head diameter, head height).
CAP_HEADS = {
    2.0: (3.8, 2.0), 2.5: (4.5, 2.5), 3.0: (5.5, 3.0), 4.0: (7.0, 4.0),
    5.0: (8.5, 5.0), 6.0: (10.0, 6.0), 8.0: (13.0, 8.0), 10.0: (16.0, 10.0),
}

#: Hex nut across-flats and thickness, ISO 4032.
NUTS = {
    2.0: (4.0, 1.6), 2.5: (5.0, 2.0), 3.0: (5.5, 2.4), 4.0: (7.0, 3.2),
    5.0: (8.0, 4.7), 6.0: (10.0, 5.2), 8.0: (13.0, 6.8), 10.0: (16.0, 8.4),
}

#: Washer outer diameter and thickness, ISO 7089.
WASHERS = {
    2.0: (5.0, 0.3), 2.5: (6.0, 0.5), 3.0: (7.0, 0.5), 4.0: (9.0, 0.8),
    5.0: (10.0, 1.0), 6.0: (12.0, 1.6), 8.0: (16.0, 1.6), 10.0: (20.0, 2.0),
}

#: Common deep-groove bearings: designation -> (bore, outer diameter, width).
BEARINGS = {
    "623": (3.0, 10.0, 4.0), "624": (4.0, 13.0, 5.0), "625": (5.0, 16.0, 5.0),
    "626": (6.0, 19.0, 6.0), "608": (8.0, 22.0, 7.0), "609": (9.0, 24.0, 7.0),
    "6000": (10.0, 26.0, 8.0), "6001": (12.0, 28.0, 8.0), "6002": (15.0, 32.0, 9.0),
    "mr105": (5.0, 10.0, 4.0), "mr115": (5.0, 11.0, 4.0), "mr126": (6.0, 12.0, 4.0),
}


@dataclass(slots=True)
class Anchor:
    name: str
    kind: str
    pos: tuple[float, float, float]
    normal: tuple[float, float, float]
    size: float

    def as_dict(self) -> dict:
        return {
            "name": self.name, "kind": self.kind,
            "pos": list(self.pos), "normal": list(self.normal), "size": self.size,
        }


@dataclass(slots=True)
class Hardware:
    name: str
    scad: str
    anchors: list[Anchor] = field(default_factory=list)
    notes: str = ""


def _thread(text: str) -> float | None:
    """The M-number in a designation, if there is one.

    Not \\b after the digits. In "m3x12" the 3 is followed by an x, which is a
    word character, so the boundary never matches and the commonest way of
    writing a screw is the one that fails. Worse, "m2.5x8" matched only the 2 —
    silently the wrong screw, which is the kind of wrong that assembles.
    """
    if match := re.search(r"\bm(\d+(?:\.\d+)?)(?![\d.])", text.lower()):
        return float(match.group(1))
    return None


def _length(text: str) -> float | None:
    """The length after the x in 'M3x12' or 'M3×12'."""
    if match := re.search(r"m\d+(?:\.\d+)?\s*[x×]\s*(\d+(?:\.\d+)?)", text.lower()):
        return float(match.group(1))
    return None


def _diameter(text: str) -> float | None:
    """A bare millimetre size, as in 'smooth rod 8mm'."""
    if match := re.search(r"(\d+(?:\.\d+)?)\s*mm", text.lower()):
        return float(match.group(1))
    return None


def screw(thread: float, length: float) -> Hardware:
    """A socket cap screw: a shank that goes in a hole, and a head that lands."""
    head_d, head_h = CAP_HEADS.get(thread, (thread * 1.8, thread))
    scad = (
        f"// M{thread:g}x{length:g} socket cap screw\n"
        f"union() {{\n"
        f"  cylinder(h={head_h}, d={head_d}, $fn=48);\n"
        f"  translate([0,0,-{length}]) cylinder(h={length}, d={thread}, $fn=32);\n"
        f"}}\n"
    )
    return Hardware(
        name=f"m{thread:g}x{length:g}-cap-screw",
        scad=scad,
        anchors=[
            # The shank is a pin: this is what makes a bolt go through a hole
            # instead of resting next to one.
            Anchor("shank", "pin", (0.0, 0.0, -length / 2), (0.0, 0.0, -1.0), thread),
            Anchor("head_face", "face", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), head_d),
        ],
        notes=f"ISO 4762 socket cap screw, M{thread:g}, {length:g}mm under head.",
    )


def nut(thread: float) -> Hardware:
    across, height = NUTS.get(thread, (thread * 1.8, thread * 0.8))
    scad = (
        f"// M{thread:g} hex nut\n"
        f"difference() {{\n"
        f"  cylinder(h={height}, d={across / 0.866:.2f}, $fn=6);\n"
        f"  translate([0,0,-1]) cylinder(h={height + 2}, d={thread}, $fn=32);\n"
        f"}}\n"
    )
    return Hardware(
        name=f"m{thread:g}-hex-nut",
        scad=scad,
        anchors=[
            Anchor("thread", "hole", (0.0, 0.0, height / 2), (0.0, 0.0, 1.0), thread),
            Anchor("seat", "face", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), across),
        ],
        notes=f"ISO 4032 hex nut, M{thread:g}, {across:g}mm across flats.",
    )


def washer(thread: float) -> Hardware:
    outer, thick = WASHERS.get(thread, (thread * 2.2, 0.8))
    scad = (
        f"// M{thread:g} washer\n"
        f"difference() {{\n"
        f"  cylinder(h={thick}, d={outer}, $fn=48);\n"
        f"  translate([0,0,-1]) cylinder(h={thick + 2}, d={thread + 0.3}, $fn=32);\n"
        f"}}\n"
    )
    return Hardware(
        name=f"m{thread:g}-washer",
        scad=scad,
        anchors=[
            Anchor("bore", "hole", (0.0, 0.0, thick / 2), (0.0, 0.0, 1.0), thread + 0.3),
            Anchor("face", "face", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), outer),
        ],
        notes=f"ISO 7089 washer, {outer:g}mm outside, {thick:g}mm thick.",
    )


def bearing(designation: str) -> Hardware:
    bore, outer, width = BEARINGS[designation]
    scad = (
        f"// {designation} deep groove bearing\n"
        f"difference() {{\n"
        f"  cylinder(h={width}, d={outer}, $fn=64);\n"
        f"  translate([0,0,-1]) cylinder(h={width + 2}, d={bore}, $fn=48);\n"
        f"}}\n"
    )
    return Hardware(
        name=f"{designation}-bearing",
        scad=scad,
        anchors=[
            # The bore takes a shaft; the outer race seats in a pocket.
            Anchor("bore", "hole", (0.0, 0.0, width / 2), (0.0, 0.0, 1.0), bore),
            Anchor("outer", "face", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), outer),
        ],
        notes=f"{designation}: {bore:g}mm bore, {outer:g}mm outside, {width:g}mm wide.",
    )


def rod(diameter: float, length: float = 100.0) -> Hardware:
    scad = f"// {diameter:g}mm rod\ncylinder(h={length}, d={diameter}, $fn=48);\n"
    return Hardware(
        name=f"rod-{diameter:g}mm",
        scad=scad,
        anchors=[
            Anchor("end_a", "pin", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), diameter),
            Anchor("end_b", "pin", (0.0, 0.0, length), (0.0, 0.0, 1.0), diameter),
        ],
        notes=f"{diameter:g}mm shaft, {length:g}mm long. Cut to length.",
    )


def extrusion(size: float = 20.0, length: float = 200.0) -> Hardware:
    scad = (
        f"// {size:g}x{size:g} aluminium extrusion, {length:g}mm\n"
        f"difference() {{\n"
        f"  cube([{size}, {size}, {length}], center=false);\n"
        f"  translate([{size/2}, {size/2}, -1]) cylinder(h={length + 2}, d={size/4}, $fn=24);\n"
        f"}}\n"
    )
    return Hardware(
        name=f"extrusion-{size:g}x{size:g}",
        scad=scad,
        anchors=[
            Anchor("end_a", "face", (size / 2, size / 2, 0.0), (0.0, 0.0, -1.0), size),
            Anchor("end_b", "face", (size / 2, size / 2, length), (0.0, 0.0, 1.0), size),
        ],
        notes=f"{size:g}x{size:g} profile, {length:g}mm. Cut to length.",
    )


def make(description: str) -> Hardware | None:
    """Build the hardware a description names, or nothing if it names none.

    Returning nothing is the honest answer for "widget" or "phone stand" —
    those want designing, not looking up, and pretending otherwise would put a
    made-up solid into an assembly.
    """
    text = description.strip().lower()
    if not text:
        return None

    for designation in sorted(BEARINGS, key=len, reverse=True):
        if re.search(rf"(?<![a-z0-9]){designation}(?![a-z0-9])", text) and "bearing" in text:
            return bearing(designation)

    thread = _thread(text)
    if thread is not None:
        if "nut" in text:
            return nut(thread)
        if "washer" in text:
            return washer(thread)
        if any(word in text for word in ("screw", "bolt", "cap")):
            return screw(thread, _length(text) or thread * 4)

    if "extrusion" in text or "2020" in text:
        return extrusion(_diameter(text) or 20.0)

    if "rod" in text or "shaft" in text:
        if (diameter := _diameter(text)) is not None:
            return rod(diameter)

    return None


def catalogue() -> list[str]:
    """Every designation this can generate, for telling someone what is covered."""
    out = [f"M{t:g}x{t*4:g} cap screw" for t in sorted(CAP_HEADS)]
    out += [f"M{t:g} hex nut" for t in sorted(NUTS)]
    out += [f"M{t:g} washer" for t in sorted(WASHERS)]
    out += [f"{b} bearing" for b in sorted(BEARINGS)]
    out += ["smooth rod <n>mm", "2020 extrusion"]
    return out
