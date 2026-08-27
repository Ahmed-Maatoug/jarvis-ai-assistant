"""Hazard classes and what must never share a shelf — or a beaker.

An inventory that only counts bottles is a worse tool than one that knows what
is in them. The pairs below are the standard, well-documented incompatibilities
every lab safety sheet carries: hypochlorite with ammonia, oxidisers with
fuels, water-reactive metals with water. Encoding them means a formulation gets
checked before it is mixed rather than after.

Classification is by name because that is what a person actually types. It is
deliberately conservative: an unrecognised substance comes back UNKNOWN and is
reported as unknown, never quietly assumed to be safe.
"""

from __future__ import annotations

from dataclasses import dataclass

# Hazard classes, in the sense a storage cabinet uses them.
OXIDISER = "oxidiser"
FLAMMABLE = "flammable"
ACID = "acid"
BASE = "base"
WATER_REACTIVE = "water_reactive"
TOXIC = "toxic"
CORROSIVE = "corrosive"
PEROXIDE = "peroxide"
INERT = "inert"
UNKNOWN = "unknown"

ALL_CLASSES = (
    OXIDISER, FLAMMABLE, ACID, BASE, WATER_REACTIVE,
    TOXIC, CORROSIVE, PEROXIDE, INERT, UNKNOWN,
)

# Substring -> class. Ordered most specific first, since "hydrochloric acid"
# must not be caught by a bare "acid" rule before its own entry is seen.
_NAME_HINTS: tuple[tuple[str, str], ...] = (
    ("sodium hypochlorite", OXIDISER),
    ("hypochlorite", OXIDISER),
    ("bleach", OXIDISER),
    ("hydrogen peroxide", PEROXIDE),
    ("peroxide", PEROXIDE),
    ("potassium permanganate", OXIDISER),
    ("permanganate", OXIDISER),
    ("nitrate", OXIDISER),
    ("chlorate", OXIDISER),
    ("perchlorate", OXIDISER),
    ("dichromate", OXIDISER),
    ("nitric acid", OXIDISER),      # oxidising acid: the oxidiser rules matter more
    ("sulfuric acid", ACID),
    ("hydrochloric acid", ACID),
    ("muriatic", ACID),
    ("acetic acid", ACID),
    ("citric acid", ACID),
    ("phosphoric acid", ACID),
    ("formic acid", ACID),
    ("sodium hydroxide", BASE),
    ("potassium hydroxide", BASE),
    ("caustic", BASE),
    ("lye", BASE),
    ("ammonia", BASE),
    ("ammonium hydroxide", BASE),
    ("sodium metal", WATER_REACTIVE),
    ("potassium metal", WATER_REACTIVE),
    ("lithium metal", WATER_REACTIVE),
    ("calcium carbide", WATER_REACTIVE),
    ("acetone", FLAMMABLE),
    ("ethanol", FLAMMABLE),
    ("isopropyl", FLAMMABLE),
    ("methanol", FLAMMABLE),
    ("toluene", FLAMMABLE),
    ("xylene", FLAMMABLE),
    ("hexane", FLAMMABLE),
    ("ether", FLAMMABLE),
    ("white spirit", FLAMMABLE),
    ("turpentine", FLAMMABLE),
    ("cyanide", TOXIC),
    ("mercury", TOXIC),
    ("methylene chloride", TOXIC),
    ("chloroform", TOXIC),
    ("water", INERT),
    ("distilled water", INERT),
    ("sodium chloride", INERT),
    ("glycerol", INERT),
    ("glycerin", INERT),
    ("borax", INERT),
    ("sodium borate", INERT),
    ("pva", INERT),
    ("polyvinyl", INERT),
    ("starch", INERT),
    ("baking soda", BASE),
    ("sodium bicarbonate", BASE),
)


@dataclass(frozen=True, slots=True)
class Incompatibility:
    severity: str      # "danger" or "caution"
    what: str          # what happens
    advice: str


# Class-level rules. Keyed on a frozenset so order never matters.
_RULES: dict[frozenset[str], Incompatibility] = {
    frozenset({OXIDISER, BASE}): Incompatibility(
        "danger",
        "hypochlorite bleach with ammonia or amines releases chloramine gas",
        "Do not combine. Ventilate and keep these on separate shelves.",
    ),
    frozenset({OXIDISER, ACID}): Incompatibility(
        "danger",
        "hypochlorite with acid releases chlorine gas",
        "Do not combine. This is the most common serious accident in home chemistry.",
    ),
    frozenset({OXIDISER, FLAMMABLE}): Incompatibility(
        "danger",
        "oxidiser with fuel can ignite or detonate, sometimes without a spark",
        "Never store together. Keep oxidisers in their own cabinet.",
    ),
    frozenset({OXIDISER, TOXIC}): Incompatibility(
        "danger",
        "oxidisers can liberate toxic gas from cyanide and sulfide salts",
        "Do not combine.",
    ),
    frozenset({ACID, BASE}): Incompatibility(
        "caution",
        "neutralisation is strongly exothermic and can boil and spit",
        "Add slowly, acid into water, with cooling and eye protection.",
    ),
    frozenset({WATER_REACTIVE, INERT}): Incompatibility(
        "danger",
        "alkali metals and carbides react violently with water, releasing hydrogen",
        "Keep dry. Store under oil, away from any aqueous solution.",
    ),
    frozenset({WATER_REACTIVE, ACID}): Incompatibility(
        "danger",
        "violent reaction with any aqueous acid",
        "Do not combine.",
    ),
    frozenset({PEROXIDE, FLAMMABLE}): Incompatibility(
        "danger",
        "peroxides with organics form shock-sensitive mixtures",
        "Do not combine or store together.",
    ),
    frozenset({PEROXIDE, ACID}): Incompatibility(
        "caution",
        "acidified peroxide is a strong oxidiser and decomposes exothermically",
        "Only in dilute solution, with cooling.",
    ),
}


# Some hazards belong to a compound, not a class. Classing every toxic
# substance as "evolves HCN with acid" flagged copper sulfate and hydrochloric
# acid as lethal, which it is not — and a false danger is how you teach someone
# to stop reading the warnings.
_GAS_FORMERS = ("cyanide", "sulfide", "sulphide")


def _is_gas_former(name: str) -> bool:
    lowered = name.lower()
    return any(salt in lowered for salt in _GAS_FORMERS)


def specific_warnings(items: list[tuple[str, str]]) -> list[str]:
    """Pairings that depend on the actual substance, not its class."""
    out: list[str] = []
    for index, (name, hazard) in enumerate(items):
        for other_name, other_hazard in items[index + 1:]:
            acid_on_salt = (
                (hazard == ACID and _is_gas_former(other_name))
                or (other_hazard == ACID and _is_gas_former(name))
            )
            if acid_on_salt:
                out.append(
                    f"[DANGER] {name} + {other_name}: acid on a cyanide or sulfide salt "
                    "evolves hydrogen cyanide or hydrogen sulfide. Do not combine under "
                    "any circumstances."
                )
    return out


#: GHS hazard statements mapped onto the classes this module reasons about.
#: Ordered by how much the class constrains storage — a substance that is both
#: oxidising and corrosive has to be filed under the one that decides what it
#: may stand beside.
_GHS_TO_CLASS = (
    ("H271", OXIDISER), ("H272", OXIDISER), ("H270", OXIDISER),
    ("H260", WATER_REACTIVE), ("H261", WATER_REACTIVE),
    ("H242", PEROXIDE), ("H241", PEROXIDE), ("H240", PEROXIDE),
    ("H314", CORROSIVE), ("H290", CORROSIVE),
    ("H300", TOXIC), ("H301", TOXIC), ("H310", TOXIC), ("H330", TOXIC),
    ("H331", TOXIC), ("H311", TOXIC),
    ("H224", FLAMMABLE), ("H225", FLAMMABLE), ("H226", FLAMMABLE),
    ("H220", FLAMMABLE), ("H221", FLAMMABLE), ("H222", FLAMMABLE),
    ("H228", FLAMMABLE),
)


def classify_from_ghs(hazard_codes: list[str]) -> str:
    """Hazard class from real GHS statements.

    Far better than reading the name, because it comes from the published
    classification rather than from whether somebody happened to call the
    bottle "acid". Returns UNKNOWN when nothing maps, so the caller can fall
    back rather than guess.
    """
    joined = " ".join(hazard_codes)
    for code, hazard in _GHS_TO_CLASS:
        if code in joined:
            return hazard
    return UNKNOWN


def classify(name: str) -> str:
    """Hazard class for a substance, for the purpose of storing it.

    The curated hints come first and GHS second, which looks backwards until
    you notice the two are answering different questions. GHS classifies harm
    to a person: hydrogen peroxide is corrosive, sodium hypochlorite is
    corrosive. This module decides what may stand on a shelf beside what, and
    for that, peroxide and oxidiser are the answers that matter — a peroxide
    ages into a shock-sensitive solid, which no H-code says.

    So curation wins where it has an opinion, and GHS covers the enormous tail
    it does not: any of PubChem's compounds, once looked up, instead of the
    hundred or so names anybody thought to list.
    """
    lowered = name.strip().lower()
    if not lowered:
        return UNKNOWN

    for hint, hazard in _NAME_HINTS:
        if hint in lowered:
            return hazard

    try:
        from mcp_substances.pubchem import cached

        # Cache only. A network round trip here would put a web request behind
        # every row of an inventory listing.
        known = cached(lowered) or cached(name.strip())
        if known and known.hazards:
            return classify_from_ghs(known.hazards)
    except Exception:  # noqa: BLE001
        pass
    return UNKNOWN


def check_pair(a_class: str, b_class: str) -> Incompatibility | None:
    """Whether two hazard classes must be kept apart."""
    if a_class == UNKNOWN or b_class == UNKNOWN:
        return None
    return _RULES.get(frozenset({a_class, b_class}))


def check_mixture(items: list[tuple[str, str]]) -> list[str]:
    """Warnings for a set of (name, hazard_class) about to be combined.

    Unknowns are reported rather than passed over: "I do not know what this is"
    is useful information before mixing, and silence would read as approval.
    """
    warnings: list[str] = []
    seen_unknown: list[str] = []

    for index, (name, hazard) in enumerate(items):
        if hazard == UNKNOWN:
            seen_unknown.append(name)
        for other_name, other_hazard in items[index + 1:]:
            if (problem := check_pair(hazard, other_hazard)) is not None:
                warnings.append(
                    f"[{problem.severity.upper()}] {name} + {other_name}: "
                    f"{problem.what}. {problem.advice}"
                )

    warnings.extend(specific_warnings(items))

    if seen_unknown:
        warnings.append(
            "[UNKNOWN] No hazard data for: "
            + ", ".join(seen_unknown)
            + ". Check a safety data sheet before mixing - this is not a clean bill of health."
        )
    return warnings


def storage_advice(hazard: str) -> str:
    return {
        OXIDISER: "Separate cabinet, away from fuels, acids and organics.",
        FLAMMABLE: "Flammables cabinet, away from oxidisers and ignition sources.",
        ACID: "Acid cabinet, below eye level, away from bases and metals.",
        BASE: "Away from acids. Bases attack aluminium and glass over time.",
        WATER_REACTIVE: "Dry storage under oil. Never near aqueous solutions.",
        TOXIC: "Locked storage, clearly labelled, away from anything acidic.",
        CORROSIVE: "Corrosives cabinet with secondary containment.",
        PEROXIDE: "Cool, dark, dated on opening. Peroxides age into shock-sensitive solids.",
        INERT: "General shelf.",
        UNKNOWN: "Unclassified - find the safety data sheet before storing near anything else.",
    }.get(hazard, "General shelf.")
