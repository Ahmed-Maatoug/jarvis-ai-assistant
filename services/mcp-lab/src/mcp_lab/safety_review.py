"""Reading a formulation against what the substances in it actually are.

The lab already checks hazard classes against each other — an acid must not
meet a cyanide, a peroxide must not meet a flammable. That catches the pairings
but says nothing about the substances themselves: whether one of them boils at
room temperature, whether the fumes are the danger rather than the liquid,
whether it is fatal inhaled.

That is published for every compound PubChem holds, so it is fetched rather
than guessed. Nothing here is recalled from memory. A substance with no
published classification is reported as unclassified, which is not the same as
safe and is said in those words.

This reports before a mixture is made. It is the difference between "these two
classes are incompatible" and "this one is fatal if inhaled and boils at 56°C,
so the fume hood is not optional".
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Statements that change how something must be handled, rather than how it
#: must be stored. These are the ones worth putting in front of someone before
#: they open the bottle.
_HANDLING = {
    "H300": "fatal if swallowed",
    "H301": "toxic if swallowed",
    "H310": "fatal in contact with skin",
    "H311": "toxic in contact with skin",
    "H314": "causes severe burns to skin and eyes",
    "H315": "causes skin irritation",
    "H317": "may cause an allergic skin reaction",
    "H318": "causes serious eye damage",
    "H319": "causes serious eye irritation",
    "H330": "fatal if inhaled",
    "H331": "toxic if inhaled",
    "H334": "may cause asthma or breathing difficulty if inhaled",
    "H335": "may cause respiratory irritation",
    "H336": "may cause drowsiness or dizziness",
    "H340": "may cause genetic defects",
    "H350": "may cause cancer",
    "H351": "suspected of causing cancer",
    "H360": "may damage fertility or the unborn child",
    "H370": "causes damage to organs",
    "H372": "damages organs through prolonged exposure",
}

#: What each of those demands in practice. A hazard statement nobody acts on is
#: decoration.
_PRECAUTION = {
    "inhal": "Work in a fume hood or outdoors. Do not rely on an open window.",
    "skin": "Gloves rated for this substance, not thin nitrile examination gloves.",
    "eye": "Sealed goggles. Ordinary safety glasses do not stop a splash from below.",
    "swallow": "Nothing to eat or drink at the bench, and label every vessel.",
    "cancer": "Minimise exposure entirely; there is no threshold below which this is fine.",
    "organ": "Repeated small exposures accumulate. Track how often you handle it.",
}


@dataclass(slots=True)
class SubstanceNote:
    name: str
    known: bool = False
    signal: str = ""
    formula: str = ""
    handling: list[str] = field(default_factory=list)
    volatile: str = ""
    flammable: str = ""

    @property
    def serious(self) -> bool:
        return self.signal.lower() == "danger" or any(
            "fatal" in h or "severe" in h or "cancer" in h for h in self.handling
        )


@dataclass(slots=True)
class FormulationReview:
    notes: list[SubstanceNote] = field(default_factory=list)
    precautions: list[str] = field(default_factory=list)
    unclassified: list[str] = field(default_factory=list)

    @property
    def worst(self) -> str:
        if any(n.serious for n in self.notes):
            return "danger"
        if any(n.signal for n in self.notes):
            return "warning"
        return "none"


def _look_up(name: str):
    """PubChem data for one ingredient, cache first.

    The cache is consulted before the network so a formulation of six things
    does not become six web requests every time it is shown. A miss fetches
    once and is kept.
    """
    from mcp_substances import pubchem as P

    if (hit := P.cached(name)) is not None:
        return hit
    try:
        return P.lookup(name)
    except Exception:  # noqa: BLE001
        return None


def note_for(name: str) -> SubstanceNote:
    note = SubstanceNote(name=name)
    substance = _look_up(name)
    if substance is None:
        return note

    note.known = True
    note.signal = substance.signal
    note.formula = substance.formula

    seen: set[str] = set()
    for hazard in substance.hazards:
        code = hazard.split(":")[0].strip()
        if code in _HANDLING and code not in seen:
            seen.add(code)
            note.handling.append(_HANDLING[code])

    # Two physical facts that decide whether the fumes or the liquid is the
    # problem, which no hazard code says on its own.
    properties = substance.properties
    if boiling := properties.get("Boiling Point"):
        note.volatile = boiling
    if flash := properties.get("Flash Point"):
        note.flammable = flash
    return note


def review(names: list[str]) -> FormulationReview:
    """Look over the substances in a formulation, one at a time."""
    result = FormulationReview()
    for name in names:
        note = note_for(name)
        result.notes.append(note)
        if not note.known or (not note.signal and not note.handling):
            result.unclassified.append(name)

    joined = " ".join(h for n in result.notes for h in n.handling).lower()
    for cue, advice in _PRECAUTION.items():
        if cue in joined and advice not in result.precautions:
            result.precautions.append(advice)
    return result


def render(result: FormulationReview) -> str:
    if not result.notes:
        return "Nothing in the formulation to check."

    lines: list[str] = []
    for note in result.notes:
        if not note.known:
            lines.append(f"  {note.name}: not found in PubChem — nothing could be checked.")
            continue

        head = f"  {note.name}"
        if note.formula:
            head += f"  ({note.formula})"
        if note.signal:
            head += f"  — {note.signal.upper()}"
        lines.append(head)
        for hazard in note.handling[:5]:
            lines.append(f"      {hazard}")
        if note.volatile:
            lines.append(f"      boils at {note.volatile}")
        if note.flammable:
            lines.append(f"      flash point {note.flammable}")
        if not note.handling and not note.signal:
            lines.append("      no published GHS classification — that is not the same as safe")

    out = ["What is in this, as published:", *lines]

    if result.precautions:
        out.extend(["", "What that means at the bench:"])
        out.extend(f"  {p}" for p in result.precautions)

    if result.unclassified:
        out.extend([
            "",
            "Nothing published for: " + ", ".join(result.unclassified),
            "  Treat an unclassified substance as unknown rather than harmless.",
        ])

    return "\n".join(out)
