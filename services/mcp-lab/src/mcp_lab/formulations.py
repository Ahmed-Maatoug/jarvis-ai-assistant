"""Formulations — a recipe as an ordered list of things you do to a vessel.

The workshop analogue is an assembly: parts in a defined order producing one
object. Here the parts are volumes and the order matters far more, because
adding acid to water and water to acid are not the same operation.

Steps are deliberately shaped for two audiences at once. A person reads them as
instructions; the 3D bench reads them as an animation timeline, which is why
each pour carries a colour and a volume rather than just a name.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

LAB = Path("data/formulations")

ACTIONS = ("pour", "stir", "heat", "wait", "observe")

# Colour by hazard class, so the bench reads at a glance and matches the
# console palette rather than inventing a second colour language.
_HAZARD_COLOUR = {
    "oxidiser": "#ffb340",
    "flammable": "#f2738c",
    "acid": "#e6d973",
    "base": "#6be0ad",
    "water_reactive": "#ff4d6a",
    "toxic": "#a69ef2",
    "corrosive": "#ff9a4c",
    "peroxide": "#52c7e6",
    "inert": "#8fb6c4",
    "unknown": "#5b7a86",
}


def colour_for(hazard: str) -> str:
    return _HAZARD_COLOUR.get(hazard, _HAZARD_COLOUR["unknown"])


def safe_name(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.strip())
    return (cleaned or "formulation")[:60]


def unused_name(name: str) -> str:
    """A name that is not already taken, by suffixing if it is.

    Sending a project to the lab derives the formulation's name from the
    project's, which silently overwrote an existing recipe of the same name —
    a hand-written procedure was replaced by a generated one with no warning.
    Nothing on the bench should be destroyed as a side effect of creating
    something else.
    """
    base = safe_name(name)
    if not (LAB / f"{base}.json").exists():
        return base
    for suffix in range(2, 100):
        candidate = f"{base}-{suffix}"
        if not (LAB / f"{candidate}.json").exists():
            return candidate
    return f"{base}-{int(datetime.now(timezone.utc).timestamp())}"


@dataclass(slots=True)
class Step:
    action: str
    chemical: str = ""
    amount: float = 0.0
    unit: str = "ml"
    seconds: float = 0.0
    note: str = ""
    hazard: str = "unknown"
    colour: str = "#5b7a86"

    def describe(self, index: int) -> str:
        if self.action == "pour":
            line = f"{index}. Add {self.amount:g} {self.unit} of {self.chemical}"
        elif self.action == "stir":
            line = f"{index}. Stir for {self.seconds:g}s"
        elif self.action == "heat":
            line = f"{index}. Heat for {self.seconds:g}s"
        elif self.action == "wait":
            line = f"{index}. Wait {self.seconds:g}s"
        else:
            line = f"{index}. Observe"
        return f"{line} - {self.note}" if self.note else line


@dataclass(slots=True)
class Formulation:
    name: str
    vessel: str = "beaker"
    notes: str = ""
    steps: list[Step] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    updated_at: str = ""

    @property
    def path(self) -> Path:
        return LAB / f"{safe_name(self.name)}.json"

    def chemicals(self) -> list[str]:
        """Every substance the formulation touches, in first-use order."""
        seen: list[str] = []
        for step in self.steps:
            if step.chemical and step.chemical not in seen:
                seen.append(step.chemical)
        return seen

    def totals(self) -> list[tuple[str, float]]:
        """How much of each substance the whole formulation consumes."""
        totals: dict[str, float] = {}
        for step in self.steps:
            if step.action == "pour" and step.chemical:
                totals[step.chemical] = totals.get(step.chemical, 0.0) + step.amount
        return sorted(totals.items())

    def save(self) -> Path:
        LAB.mkdir(parents=True, exist_ok=True)
        self.updated_at = datetime.now(timezone.utc).isoformat()
        payload = asdict(self)
        payload["steps"] = [asdict(s) for s in self.steps]
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return self.path

    @classmethod
    def load(cls, name: str) -> "Formulation | None":
        path = LAB / f"{safe_name(name)}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        steps = [Step(**s) for s in data.pop("steps", []) if isinstance(s, dict)]
        data.pop("path", None)
        known = {f for f in cls.__dataclass_fields__} - {"steps"}
        return cls(steps=steps, **{k: v for k, v in data.items() if k in known})

    @classmethod
    def all(cls) -> list["Formulation"]:
        if not LAB.is_dir():
            return []
        out = [f for p in sorted(LAB.glob("*.json")) if (f := cls.load(p.stem))]
        return sorted(out, key=lambda f: f.updated_at, reverse=True)
