"""How much gap to leave between two parts that meet.

This is the number nobody guesses correctly, and getting it wrong is invisible
until the print is finished. Too tight and the parts will not go together, or
go together once and never come apart. Too loose and the thing rattles. The
carousel in the web shooter was modelled 1mm under its bore, which reads as
sensible and is roughly twice what a rotating fit actually wants.

Printed clearances are not machined clearances. A 3D printer lays down a bead
of finite width, holes come out undersized as the plastic pulls inward, and the
first layer squashes outward — so a fit that would be correct on a lathe binds
solid on a printer. The numbers here are the printed ones.

They are also diameters, not radii. Half of all fit mistakes are that.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Fit:
    name: str
    #: Added to the hole diameter, in mm. Negative means interference.
    clearance_mm: float
    description: str


#: Named fits, loosest last. Chosen for FDM in PLA or PETG at a 0.4mm nozzle,
#: which is what almost everything here is printed in.
FITS: tuple[Fit, ...] = (
    Fit("press", 0.0,
        "driven in with force and not coming out — for permanent joints"),
    Fit("snug", 0.15,
        "goes together by hand and stays put — the default for something "
        "assembled once"),
    Fit("close running", 0.30,
        "turns with a little drag — hinges and anything that moves slowly"),
    Fit("free running", 0.50,
        "spins freely — bearings, axles, a cartridge carousel"),
    Fit("loose", 0.80,
        "drops in with obvious play — for parts that must align themselves"),
)

BY_NAME = {f.name: f for f in FITS}


def clearance_for(kind: str, nominal_mm: float = 0.0) -> float:
    """The gap a named fit wants, in mm on the diameter.

    Large features need slightly more than small ones — the same percentage of
    shrinkage is more absolute millimetres — so the clearance grows gently
    rather than staying flat across a range from 3mm pins to 50mm bores.
    """
    fit = BY_NAME.get(kind.strip().lower())
    if fit is None:
        return BY_NAME["snug"].clearance_mm
    if fit.clearance_mm <= 0 or nominal_mm <= 20:
        return fit.clearance_mm
    return round(fit.clearance_mm * (1.0 + (nominal_mm - 20.0) / 100.0), 2)


def hole_for(pin_mm: float, kind: str = "snug") -> float:
    """What to make the hole, given the pin."""
    return round(pin_mm + clearance_for(kind, pin_mm), 2)


def pin_for(hole_mm: float, kind: str = "snug") -> float:
    """What to make the pin, given the hole."""
    return round(hole_mm - clearance_for(kind, hole_mm), 2)


def describe(hole_mm: float, pin_mm: float) -> str:
    """Name the fit two real dimensions actually produce.

    The useful direction. A part is usually already modelled and the question
    is whether what was drawn will behave the way it was meant to.
    """
    gap = round(hole_mm - pin_mm, 3)

    if gap < -0.25:
        return (
            f"{abs(gap):.2f}mm interference — that will not go together without "
            "splitting something. Even a press fit wants no more than about "
            "0.1mm on a printed part."
        )
    if gap < 0.05:
        return f"{gap:.2f}mm — a press fit. Needs force, and will not come apart."

    closest = min(FITS, key=lambda f: abs(clearance_for(f.name, hole_mm) - gap))
    want = clearance_for(closest.name, hole_mm)

    if abs(gap - want) <= 0.12:
        return f"{gap:.2f}mm — a {closest.name} fit: {closest.description}."
    if gap > clearance_for("loose", hole_mm) + 0.2:
        return (
            f"{gap:.2f}mm — looser than anything with a name. It will rattle. "
            f"A free running fit here wants about "
            f"{clearance_for('free running', hole_mm):.2f}mm."
        )
    return (
        f"{gap:.2f}mm — between fits, closest to {closest.name} "
        f"({want:.2f}mm). {closest.description.capitalize()}."
    )


def advise(hole_mm: float, pin_mm: float, intent: str = "") -> str:
    """What the fit is, and what to change if it is not what was wanted."""
    lines = [describe(hole_mm, pin_mm)]
    wanted = BY_NAME.get(intent.strip().lower())
    if wanted is not None:
        target = clearance_for(wanted.name, hole_mm)
        gap = round(hole_mm - pin_mm, 3)
        if abs(gap - target) > 0.1:
            lines.append(
                f"For a {wanted.name} fit make the hole "
                f"{hole_for(pin_mm, wanted.name):.2f}mm, or the pin "
                f"{pin_for(hole_mm, wanted.name):.2f}mm."
            )
    return " ".join(lines)


def table() -> str:
    """Every named fit, for when you want to choose rather than check."""
    rows = [f"{'fit':<15}{'gap':>7}   what it is"]
    for fit in FITS:
        rows.append(f"{fit.name:<15}{fit.clearance_mm:>6.2f}mm   {fit.description}")
    rows.append("")
    rows.append("Gaps are on the diameter, not the radius, and are for printed "
                "parts — a machined fit of the same name is far tighter.")
    return "\n".join(rows)
