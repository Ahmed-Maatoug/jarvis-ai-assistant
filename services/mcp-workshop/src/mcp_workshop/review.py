"""Reading a build for whether it will actually work.

The workshop could already answer "do I have the parts". It could not answer
"is this the right thing to make it out of", which is the question that decides
whether a bracket holds or a housing sags in a hot car.

Materials are inferred from part names, because that is where people put them —
"aluminium bracket", "PLA housing", "M3 steel bolt". No schema change, and it
works on projects that already exist. A part whose name says nothing about
material is reported as unknown rather than guessed at.

Nothing here refuses a design. It reports what it noticed and leaves the
decision where it belongs, because a workshop is full of good reasons to do
something the table calls wrong.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(slots=True)
class Finding:
    part: str
    severity: str  # "problem" | "watch" | "note"
    message: str


@dataclass(slots=True)
class Review:
    identified: dict[str, str] = field(default_factory=dict)
    unknown: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    @property
    def problems(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "problem"]


def _materials_module():
    from mcp_substances import materials as M

    return M


def _tokens(text: str) -> set[str]:
    return {t for t in text.lower().replace("-", " ").replace("/", " ").split() if len(t) > 1}


def identify(part_name: str):
    """The material a part name is describing, if it names one.

    Scored on how much of the material's name the part actually contains, not
    on which word happens to be longest. "steel 304 pin" used to resolve to
    steel 1018 mild, because "steel" is longer than "304" and matched first —
    which meant the wrong alloy's numbers, and the wrong alloy named in a
    galvanic warning. The grade is the identifying part; the family word is the
    least identifying thing in the name.
    """
    M = _materials_module()
    lowered = part_name.lower()

    # A full name sitting inside the part name is unambiguous — but only on
    # word boundaries. Plain substring matching read "PLA" out of "stainless
    # plate", which is the kind of wrong that looks like a typo in the output
    # and is actually the wrong material's properties.
    exact = [
        m for m in M.ALL
        if re.search(rf"(?<![a-z0-9]){re.escape(m.name.lower())}(?![a-z0-9])", lowered)
    ]
    if exact:
        return max(exact, key=lambda m: len(m.name))

    part_tokens = _tokens(part_name)
    if not part_tokens:
        return None

    best, best_score = None, 0.0
    for material in M.ALL:
        material_tokens = _tokens(material.name)
        shared = part_tokens & material_tokens
        if not shared:
            continue
        # A grade or temper — anything with a digit — identifies a material far
        # more than its family does. "304" is worth more than "steel".
        score = sum(2.0 if any(c.isdigit() for c in t) else 1.0 for t in shared)
        # Prefer the material whose own name is mostly accounted for, so
        # "stainless" does not beat "steel 304 stainless" on a tie.
        score += len(shared) / len(material_tokens)
        if score > best_score:
            best, best_score = material, score
    return best


def review(parts: list[dict], *, service_temp: float = 0.0, load_kg: float = 0.0) -> Review:
    """Look over a set of parts and say what stands out.

    `service_temp` and `load_kg` are what the build has to survive. Given
    neither, this still catches the pairs that cannot be joined, which is the
    finding that costs the most to discover after assembly.
    """
    M = _materials_module()
    result = Review()

    resolved: list[tuple[str, object]] = []
    for part in parts:
        name = str(part.get("name", "")).strip()
        if not name:
            continue
        material = identify(name)
        if material is None:
            result.unknown.append(name)
            continue
        result.identified[name] = material.name
        resolved.append((name, material))

    # Temperature. A part that softens in service is the failure people do not
    # see coming, because it holds fine on the bench.
    if service_temp:
        for name, m in resolved:
            if m.max_service < service_temp:
                result.findings.append(Finding(
                    name, "problem",
                    f"{m.name} is only good to {m.max_service:.0f}°C and this runs at "
                    f"{service_temp:.0f}°C. It will soften or lose temper.",
                ))
            elif m.max_service < service_temp * 1.25:
                result.findings.append(Finding(
                    name, "watch",
                    f"{m.name} tops out at {m.max_service:.0f}°C, not far above the "
                    f"{service_temp:.0f}°C this sees. Little margin.",
                ))

    # Load, as a rough sanity check. A real answer needs a cross-section, which
    # the workshop does not hold — so this only catches the obviously wrong.
    if load_kg:
        newtons = load_kg * 9.81
        for name, m in resolved:
            if m.tensile < 20 and newtons > 100:
                result.findings.append(Finding(
                    name, "watch",
                    f"{m.name} is weak in tension ({m.tensile:.0f} MPa). Carrying "
                    f"{load_kg:.0f} kg needs real section, or a stronger material.",
                ))

    # Joining. Checked across every pair, since the problem is between two
    # materials rather than in either one of them.
    seen: set[frozenset[str]] = set()
    for i, (name_a, a) in enumerate(resolved):
        for name_b, b in resolved[i + 1:]:
            pair = frozenset({a.name, b.name})
            if a.name == b.name or pair in seen:
                continue
            seen.add(pair)
            if warning := M.joining_warning(a.name, b.name):
                result.findings.append(Finding(
                    f"{name_a} + {name_b}", "problem",
                    f"{a.name} against {b.name}: {warning}",
                ))

    for name in result.unknown:
        result.findings.append(Finding(
            name, "note",
            "No material in the name, so nothing was checked for this part.",
        ))
    return result


def suggest(material_name: str, *, service_temp: float = 0.0) -> list:
    """What could be used instead, when something does not meet the job.

    Its own family first. Answering "PLA will not survive 150°C" with "use cast
    iron" is technically true and useless — somebody printing a housing wants
    to know which filament survives, not to be sent to the foundry. Only when
    the family has nothing does this widen to everything else.
    """
    M = _materials_module()
    current = M.find(material_name)
    if current is None:
        return []

    needs = {
        "min_tensile": current.tensile * 0.8,
        "min_service_temp": service_temp or current.max_service,
        "prefer": "cheap",
    }
    same_family = [
        m for m in M.choose(family=current.family, **needs) if m.name != current.name
    ]
    if same_family:
        return same_family[:4]

    # Nothing in the family survives, so widen — but keep the weight in the
    # same world by not returning something five times as dense.
    wider = [
        m for m in M.choose(**needs)
        if m.name != current.name and m.density <= current.density * 3.5
    ]
    return (wider or M.choose(**needs))[:4]


def render(result: Review, *, service_temp: float = 0.0, load_kg: float = 0.0) -> str:
    lines: list[str] = []
    if result.identified:
        lines.append("Materials read from the part names:")
        for part, material in result.identified.items():
            lines.append(f"  {part:<30}{material}")
    else:
        lines.append("No part name named a material, so nothing could be checked.")

    conditions = []
    if service_temp:
        conditions.append(f"{service_temp:.0f}°C")
    if load_kg:
        conditions.append(f"{load_kg:.0f} kg")
    if conditions:
        lines.append(f"\nChecked against: {', '.join(conditions)}")

    problems = [f for f in result.findings if f.severity == "problem"]
    watches = [f for f in result.findings if f.severity == "watch"]
    notes = [f for f in result.findings if f.severity == "note"]

    if problems:
        lines.append("\nProblems:")
        lines.extend(f"  {f.part}: {f.message}" for f in problems)
    if watches:
        lines.append("\nWorth a look:")
        lines.extend(f"  {f.part}: {f.message}" for f in watches)
    if notes:
        lines.append("\nNot checked:")
        lines.extend(f"  {f.part}" for f in notes)
    if not problems and not watches:
        lines.append("\nNothing stands out in what could be checked.")

    return "\n".join(lines)
