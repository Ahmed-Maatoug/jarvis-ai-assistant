"""What things are made of, and what that means for building with them.

PubChem knows compounds. It does not know that 6061-T6 work-hardens, that PLA
creeps at 60°C, or that you cannot weld aluminium to steel. Engineering
materials are a different body of knowledge and there is no free API with real
coverage — so this is a curated table, and it is honest about being one.

The numbers are typical values for the common temper or grade, in SI. Real
stock varies with heat treatment, direction of rolling, moisture and age, so
these size a design rather than certify it. Anything load-bearing or
life-critical needs the actual mill certificate, and the tools say so.

Chosen for what a workshop actually reaches for. A table of ten thousand alloys
nobody stocks is not more useful than one of a hundred that answers the
question "what should I make this out of".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class Material:
    name: str
    family: str
    #: kg/m³
    density: float
    #: MPa, ultimate tensile
    tensile: float
    #: MPa, yield (0.2% offset where it applies)
    yield_strength: float
    #: GPa
    stiffness: float
    #: °C — melting point for metals, glass transition or softening for polymers
    thermal_limit: float
    #: °C, continuous service without losing properties
    max_service: float
    #: 1 (hard) to 5 (easy) — machining, printing or working by hand
    workability: int
    #: rough USD/kg, for comparing not quoting
    cost: float
    joins: str
    notes: str

    @property
    def specific_strength(self) -> float:
        """Strength per unit weight. What matters when it has to move."""
        return self.tensile / (self.density / 1000.0)


#: Metals. Densities and moduli are physical constants; strengths are typical
#: for the stated temper and move a long way with heat treatment.
METALS = [
    Material("steel 1018 mild", "steel", 7870, 440, 370, 205, 1425, 400, 4, 1.2,
             "welds, brazes, bolts", "The default. Cheap, forgiving, rusts."),
    Material("steel A36 structural", "steel", 7850, 450, 250, 200, 1425, 400, 4, 1.0,
             "welds readily", "Structural plate and section. Ductile."),
    Material("steel 4140 alloy", "steel", 7850, 950, 655, 205, 1420, 425, 2, 2.5,
             "welds with preheat", "Shafts and gears. Heat treatable."),
    Material("steel 304 stainless", "steel", 8000, 585, 215, 193, 1400, 870, 3, 4.5,
             "welds, do not braze bare", "Kitchen and outdoor. Work hardens fast."),
    Material("steel 316 stainless", "steel", 8000, 580, 240, 193, 1375, 870, 3, 6.5,
             "welds", "Marine grade. Resists chlorides."),
    Material("aluminium 6061-T6", "aluminium", 2700, 310, 276, 68.9, 582, 170, 4, 3.5,
             "TIG welds, loses temper at the bead", "The workshop aluminium."),
    Material("aluminium 7075-T6", "aluminium", 2810, 572, 503, 71.7, 477, 120, 3, 9.0,
             "bolts and rivets, welds poorly", "Aerospace. Strong, not weldable."),
    Material("aluminium 5052-H32", "aluminium", 2680, 228, 193, 70.3, 607, 150, 5, 3.8,
             "welds well", "Bends without cracking. Sheet metal."),
    Material("copper C110", "copper", 8960, 220, 70, 117, 1085, 200, 4, 9.5,
             "solders, brazes", "Conducts everything. Soft."),
    Material("brass C360", "brass", 8500, 340, 125, 97, 900, 200, 5, 8.0,
             "solders, brazes", "Free machining. Cuts like butter."),
    Material("bronze phosphor", "bronze", 8800, 380, 190, 110, 1000, 250, 4, 11.0,
             "brazes", "Bearings and bushings. Low friction."),
    Material("titanium Ti-6Al-4V", "titanium", 4430, 950, 880, 113.8, 1660, 400, 2, 35.0,
             "TIG welds under argon only", "Strong, light, expensive, catches fire when ground."),
    Material("magnesium AZ31B", "magnesium", 1770, 260, 200, 45, 630, 150, 3, 6.0,
             "welds under cover gas", "Lightest structural metal. Burns."),
    Material("zinc ZA-8", "zinc", 6300, 374, 290, 85, 404, 100, 4, 3.0,
             "casts", "Die casting. Creeps under load."),
    Material("inconel 718", "nickel", 8190, 1375, 1100, 200, 1336, 700, 1, 60.0,
             "welds with care", "Turbines and exhausts. Eats tooling."),
    Material("lead", "lead", 11340, 18, 12, 16, 327, 80, 5, 2.5,
             "solders", "Radiation shielding and ballast. Toxic."),
    Material("cast iron grey", "iron", 7200, 250, 170, 110, 1200, 350, 3, 1.0,
             "brazes, welds poorly", "Damps vibration. Brittle. Machine tool beds."),
]

#: Polymers. thermal_limit is the glass transition for amorphous plastics and
#: the melt for semi-crystalline ones — the temperature where it stops holding
#: shape either way.
POLYMERS = [
    Material("PLA", "thermoplastic", 1240, 50, 50, 3.5, 60, 50, 5, 22.0,
             "glues with cyanoacrylate, solvent welds poorly",
             "Easiest to print. Softens in a hot car. Not structural."),
    Material("ABS", "thermoplastic", 1040, 40, 40, 2.0, 105, 85, 4, 25.0,
             "acetone welds", "Tough, warps when printing, smells."),
    Material("PETG", "thermoplastic", 1270, 50, 50, 2.1, 85, 70, 5, 25.0,
             "glues", "Prints like PLA, tougher, slight string."),
    Material("nylon PA12", "thermoplastic", 1010, 48, 45, 1.6, 178, 120, 3, 60.0,
             "welds, glue does not hold",
             "Gears and living hinges. Absorbs water, dry before printing."),
    Material("polycarbonate", "thermoplastic", 1200, 65, 62, 2.4, 147, 115, 3, 40.0,
             "solvent welds", "Nearly unbreakable, scratches easily."),
    Material("polypropylene", "thermoplastic", 905, 35, 32, 1.5, 160, 100, 3, 2.0,
             "welds, nothing glues it", "Chemical tanks and hinges."),
    Material("HDPE", "thermoplastic", 960, 30, 27, 1.0, 130, 80, 4, 1.8,
             "welds, nothing glues it", "Cutting boards and bottles. Slippery."),
    Material("PTFE teflon", "thermoplastic", 2200, 27, 23, 0.5, 327, 260, 3, 35.0,
             "nothing bonds to it", "Nothing sticks, nothing attacks it. Creeps."),
    Material("POM delrin", "thermoplastic", 1410, 70, 65, 3.1, 175, 100, 5, 15.0,
             "nothing glues it", "Best machining plastic. Gears and bearings."),
    Material("PMMA acrylic", "thermoplastic", 1180, 70, 70, 3.2, 105, 80, 4, 8.0,
             "solvent welds beautifully", "Clear, laser cuts, cracks if stressed."),
    Material("PVC rigid", "thermoplastic", 1400, 52, 45, 3.0, 82, 60, 4, 2.0,
             "solvent welds", "Pipe and sheet. Releases chlorine if burned."),
    Material("TPU 95A", "elastomer", 1210, 35, 8, 0.02, 120, 80, 3, 45.0,
             "glues with polyurethane", "Flexible prints. Seals and grips."),
    Material("PEEK", "thermoplastic", 1320, 100, 97, 3.6, 343, 250, 2, 90.0,
             "welds", "Metal replacement. Needs a 400°C hotend."),
    Material("silicone rubber", "elastomer", 1150, 10, 5, 0.01, 300, 200, 4, 20.0,
             "silicone adhesive only", "Moulds and seals. Nothing else sticks."),
    Material("nitrile rubber", "elastomer", 1250, 20, 10, 0.01, 120, 100, 4, 8.0,
             "contact adhesive", "Oil resistant. O-rings and gloves."),
    Material("EPDM rubber", "elastomer", 1150, 17, 9, 0.01, 150, 130, 4, 5.0,
             "contact adhesive", "Weather seals. Hates oil."),
]

#: Wood, composite, ceramic and glass. Wood strength is along the grain; across
#: it, a tenth of that is optimistic.
OTHERS = [
    Material("pine softwood", "wood", 500, 40, 35, 9, 250, 60, 5, 1.0,
             "glues, screws, nails", "Cheap and light. Along the grain only."),
    Material("oak hardwood", "wood", 750, 90, 80, 12, 250, 60, 3, 5.0,
             "glues, screws", "Hard, heavy, splits if not pre-drilled."),
    Material("birch plywood", "wood", 680, 60, 55, 10, 200, 60, 4, 3.0,
             "glues, screws into the face", "Strong both ways. Laser cuts."),
    Material("MDF", "wood", 750, 18, 15, 4, 200, 50, 5, 1.2,
             "glues, screws into the face only",
             "Flat and cheap. Swells with any water. Dust is nasty."),
    Material("balsa", "wood", 160, 20, 15, 3, 200, 50, 5, 20.0,
             "glues", "Almost weightless. Crushes under a thumbnail."),
    Material("carbon fibre epoxy", "composite", 1600, 600, 570, 70, 150, 120, 2, 60.0,
             "epoxy bonds only", "Stiffest per kilogram. Splinters conduct."),
    Material("glass fibre epoxy", "composite", 1900, 440, 400, 25, 150, 120, 3, 12.0,
             "epoxy bonds", "Cheaper composite. Itchy to work."),
    Material("alumina ceramic", "ceramic", 3900, 300, 300, 370, 2072, 1500, 1, 25.0,
             "cannot be joined by heat", "Hard, insulating, brittle. Grind only."),
    Material("borosilicate glass", "glass", 2230, 70, 70, 64, 820, 500, 2, 6.0,
             "fuses at temperature", "Lab glass. Survives thermal shock."),
    Material("soda-lime glass", "glass", 2500, 50, 50, 70, 720, 300, 2, 1.5,
             "fuses", "Window glass. Cracks on thermal shock."),
    Material("concrete", "mineral", 2400, 4, 4, 30, 1000, 300, 3, 0.15,
             "casts around reinforcement",
             "Strong in compression, useless in tension. Needs steel."),
]

#: A second pass, added because sixty materials is a workshop's shortlist and
#: not its stock. Same rules: typical values for the stated grade or temper,
#: SI throughout, and honest about being typical.
MORE = [
    # --- steels and irons
    Material("steel 1045 medium carbon", "steel", 7870, 625, 530, 200, 1425, 400, 3, 1.4,
             "welds with preheat", "Shafts and axles. Tougher than 1018, harder to cut."),
    Material("steel 4340 alloy", "steel", 7850, 1110, 710, 205, 1427, 425, 2, 4.0,
             "welds with preheat and post-heat", "Landing gear steel. Very tough when treated."),
    Material("steel O1 tool", "steel", 7850, 690, 415, 205, 1421, 200, 2, 6.0,
             "do not weld once hardened", "Oil-hardening. Punches, dies, knives."),
    Material("steel D2 tool", "steel", 7700, 1736, 1550, 210, 1421, 425, 1, 12.0,
             "do not weld", "Air-hardening, very wear resistant. Grind, do not cut."),
    Material("steel 17-4PH stainless", "steel", 7800, 1000, 862, 197, 1404, 315, 2, 12.0,
             "welds, then age", "Precipitation hardening. Strong and corrosion resistant."),
    Material("steel 303 stainless", "steel", 8000, 620, 240, 193, 1400, 760, 5, 5.5,
             "do not weld — sulphur cracks it", "Free machining stainless. Cuts easily."),
    Material("steel 430 stainless", "steel", 7700, 517, 345, 200, 1450, 815, 4, 3.2,
             "welds with care", "Magnetic stainless. Trim and appliances."),
    Material("spring steel 1095", "steel", 7850, 965, 570, 205, 1420, 250, 2, 3.0,
             "do not weld once tempered", "Springs and clips. Snaps rather than bends when hard."),
    Material("ductile iron 65-45-12", "iron", 7100, 448, 310, 169, 1150, 350, 3, 1.3,
             "welds poorly", "Cast iron that bends before it breaks. Gears, housings."),

    # --- light alloys
    Material("aluminium 2024-T3", "aluminium", 2780, 483, 345, 73.1, 638, 150, 3, 7.5,
             "rivets — welding cracks it", "Aircraft skin. Fatigue resistant, corrodes."),
    Material("aluminium 6063-T5", "aluminium", 2700, 186, 145, 68.9, 616, 150, 5, 3.2,
             "welds well", "Extrusion alloy. 2020 profile and window frame."),
    Material("aluminium A356 cast", "aluminium", 2685, 234, 165, 72.4, 615, 150, 4, 3.0,
             "welds", "Casting alloy. Wheels and housings."),
    Material("titanium grade 2", "titanium", 4510, 344, 275, 105, 1665, 425, 3, 22.0,
             "TIG welds under argon", "Commercially pure. Formable, corrosion proof."),
    Material("brass C260 cartridge", "brass", 8530, 525, 440, 110, 954, 200, 4, 7.5,
             "solders, brazes", "Deep drawing brass. Bends without splitting."),
    Material("copper beryllium C17200", "copper", 8250, 1380, 1170, 128, 866, 200, 3, 45.0,
             "brazes", "Springy and conductive. Non-sparking tools. Dust is toxic."),

    # --- engineering plastics
    Material("ASA", "thermoplastic", 1070, 45, 44, 2.0, 100, 85, 4, 30.0,
             "acetone welds", "ABS that survives sunlight. Outdoor prints."),
    Material("HIPS", "thermoplastic", 1040, 25, 22, 1.9, 100, 70, 5, 12.0,
             "solvent welds, dissolves in limonene", "Cheap, matte. Dissolvable support."),
    Material("PC-ABS blend", "thermoplastic", 1150, 55, 53, 2.3, 125, 100, 4, 35.0,
             "solvent welds", "Polycarbonate toughness, ABS printability."),
    Material("PVDF", "thermoplastic", 1780, 50, 45, 2.0, 177, 150, 3, 30.0,
             "welds", "Chemical resistant, UV stable. Piping and coatings."),
    Material("PSU polysulfone", "thermoplastic", 1240, 70, 69, 2.5, 185, 160, 3, 55.0,
             "solvent welds", "Autoclavable. Steam sterilisation without hazing."),
    Material("UHMWPE", "thermoplastic", 940, 40, 21, 0.8, 130, 80, 4, 6.0,
             "nothing glues it", "Slipperiest solid there is. Chain guides, wear strips."),
    Material("PET", "thermoplastic", 1380, 55, 50, 2.8, 250, 100, 4, 1.5,
             "welds", "Bottles and film. Crystallises when heated slowly."),
    Material("nylon 6", "thermoplastic", 1140, 70, 60, 2.6, 220, 120, 3, 8.0,
             "welds, glue does not hold", "Tougher than PA12, absorbs more water."),
    Material("acetal copolymer", "thermoplastic", 1410, 62, 58, 2.6, 165, 100, 5, 12.0,
             "nothing glues it", "Delrin without the centre porosity. Machines beautifully."),
    Material("epoxy resin cast", "thermoset", 1150, 60, 55, 3.0, 150, 100, 3, 15.0,
             "bonds to almost anything", "Adhesive and casting. Exothermic in bulk."),
    Material("polyurethane cast", "thermoset", 1200, 40, 35, 1.5, 120, 90, 3, 14.0,
             "bonds to most things", "Tough castings and flexible parts."),

    # --- composites, boards and fibres
    Material("aramid kevlar composite", "composite", 1440, 500, 470, 40, 425, 180, 2, 45.0,
             "epoxy bonds", "Takes impact without shattering. Almost uncuttable."),
    Material("FR4 fibreglass board", "composite", 1850, 310, 290, 22, 140, 130, 3, 20.0,
             "epoxy bonds", "PCB substrate. Dust is an irritant, cut wet."),
    Material("OSB board", "wood", 640, 20, 18, 5, 200, 50, 4, 0.6,
             "glues, screws", "Structural sheathing. Swells and never recovers."),
    Material("bamboo laminate", "wood", 700, 160, 140, 20, 200, 60, 4, 4.0,
             "glues, screws", "Stronger than most hardwood along the grain."),
    Material("maple hardwood", "wood", 705, 108, 95, 12.6, 250, 60, 3, 6.0,
             "glues, screws", "Hard, pale, closed grain. Chopping blocks and jigs."),
    Material("walnut hardwood", "wood", 610, 101, 90, 11.6, 250, 60, 4, 12.0,
             "glues, screws", "Dark and stable. Machines cleanly."),
    Material("cork", "natural", 200, 2, 1.5, 0.02, 200, 100, 5, 12.0,
             "contact adhesive", "Compresses without spreading sideways. Gaskets and grip."),

    # --- ceramics, glass and foams
    Material("zirconia ceramic", "ceramic", 6050, 900, 900, 210, 2715, 1500, 1, 60.0,
             "cannot be joined by heat", "Toughest ceramic. Blades that never dull."),
    Material("silicon carbide", "ceramic", 3100, 400, 400, 410, 2730, 1600, 1, 45.0,
             "cannot be joined by heat", "Harder than almost everything. Abrasives, armour."),
    Material("macor machinable ceramic", "ceramic", 2520, 94, 94, 66.9, 1000, 800, 4, 120.0,
             "cannot be joined by heat", "The ceramic you can put in a lathe."),
    Material("fused quartz", "glass", 2200, 48, 48, 72, 1670, 1100, 1, 40.0,
             "fuses at temperature", "Survives thermal shock and passes UV."),
    Material("EPS foam", "foam", 20, 0.25, 0.2, 0.003, 100, 70, 5, 4.0,
             "glues with non-solvent adhesive", "Packing foam. Solvents dissolve it instantly."),
    Material("XPS foam", "foam", 35, 0.45, 0.4, 0.02, 100, 75, 5, 5.0,
             "glues with non-solvent adhesive", "Denser, smoother. Carves and sands well."),
    Material("PU rigid foam", "foam", 40, 0.8, 0.7, 0.025, 120, 100, 4, 8.0,
             "glues", "Structural foam. Tooling boards and cores."),
]

ALL: list[Material] = METALS + POLYMERS + OTHERS + MORE
BY_NAME = {m.name.lower(): m for m in ALL}


def find(name: str) -> Material | None:
    """Match a material by name, tolerating how people actually type them."""
    query = name.strip().lower()
    if not query:
        return None
    if query in BY_NAME:
        return BY_NAME[query]
    # "6061", "stainless", "delrin" — a partial name is what people say out loud.
    matches = [m for m in ALL if query in m.name.lower()]
    if not matches:
        matches = [m for m in ALL if any(w in m.name.lower() for w in query.split())]
    return matches[0] if len(matches) >= 1 else None


def search(query: str) -> list[Material]:
    q = query.strip().lower()
    if not q:
        return []
    return [m for m in ALL if q in m.name.lower() or q in m.family.lower() or q in m.notes.lower()]


def choose(
    *,
    min_tensile: float = 0.0,
    max_density: float = 0.0,
    min_service_temp: float = 0.0,
    max_cost: float = 0.0,
    family: str = "",
    prefer: str = "strength",
) -> list[Material]:
    """Materials that meet a set of requirements, best first.

    `prefer` decides the ordering when several qualify: strength, light (best
    strength per kilogram), cheap, easy (most workable), or hot (highest
    service temperature). Ordering is where the judgement lives — the filter
    only says what is possible.
    """
    candidates: Iterable[Material] = ALL
    if family:
        candidates = [m for m in candidates if family.lower() in m.family.lower()]
    if min_tensile:
        candidates = [m for m in candidates if m.tensile >= min_tensile]
    if max_density:
        candidates = [m for m in candidates if m.density <= max_density]
    if min_service_temp:
        candidates = [m for m in candidates if m.max_service >= min_service_temp]
    if max_cost:
        candidates = [m for m in candidates if m.cost <= max_cost]

    key = {
        "strength": lambda m: -m.tensile,
        "light": lambda m: -m.specific_strength,
        "cheap": lambda m: m.cost,
        "easy": lambda m: (-m.workability, m.cost),
        "hot": lambda m: -m.max_service,
        "stiff": lambda m: -m.stiffness,
    }.get(prefer, lambda m: -m.tensile)
    return sorted(candidates, key=key)


def describe(material: Material) -> str:
    return "\n".join([
        f"{material.name}  ({material.family})",
        f"  density        {material.density:>7.0f} kg/m³",
        f"  tensile        {material.tensile:>7.0f} MPa   yield {material.yield_strength:.0f} MPa",
        f"  stiffness      {material.stiffness:>7.1f} GPa",
        f"  strength/weight{material.specific_strength:>7.0f} kN·m/kg",
        f"  melts/softens  {material.thermal_limit:>7.0f} °C   usable to {material.max_service:.0f} °C",
        f"  workability    {material.workability}/5          about ${material.cost:.2f}/kg",
        f"  joining        {material.joins}",
        f"  {material.notes}",
    ])


#: Pairs that must not be brought together. Galvanic numbers are a spectrum,
#: not a rule, so this covers the ones that actually bite in a workshop.
INCOMPATIBLE = [
    (("aluminium", "steel"), "galvanic corrosion in any damp — isolate with nylon or paint"),
    (("aluminium", "copper"), "strong galvanic couple — the aluminium goes first"),
    (("aluminium", "brass"), "galvanic corrosion — isolate the joint"),
    (("magnesium", "steel"), "magnesium is sacrificial and will corrode away"),
    (("copper", "zinc"), "galvanic couple in damp conditions"),
    (("PTFE", "anything"), "nothing bonds to PTFE — it has to be clamped or threaded"),
    (("polypropylene", "anything"), "adhesives do not hold on PP — weld it or use fasteners"),
    (("HDPE", "anything"), "adhesives do not hold on HDPE — weld it or use fasteners"),
]


def joining_warning(first: str, second: str) -> str:
    """Whether these two can sit together, and what goes wrong if they do."""
    a, b = first.strip().lower(), second.strip().lower()
    for (x, y), reason in INCOMPATIBLE:
        # Both sides lowered. The table is written the way the materials are
        # spelled, and "PTFE" never matched "ptfe teflon" until it was folded.
        x, y = x.lower(), y.lower()
        if y == "anything" and (x in a or x in b):
            return reason
        if (x in a and y in b) or (x in b and y in a):
            return reason
    return ""
