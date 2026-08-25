"""What you end up with, and whether it worked.

A procedure that runs and says nothing is a stopwatch. The point of a bench is
the result: what formed, what it looks like, whether it did what you wanted.

This predicts outcomes for combinations that have a known, characteristic
result — cross-linking, neutralisation, gas evolution, dissolution — and says
so plainly when it does not recognise one, rather than inventing chemistry.
"Two things dissolved in water" is an honest answer; a made-up product name is
not, and would be believed.

Dangerous combinations get an outcome too, deliberately. The lab refuses to run
them, but refusing without saying why teaches nothing, and someone who does not
know what bleach and ammonia make is exactly the person who needs telling.
Describing a consequence is the opposite of a recipe.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class Outcome:
    product: str
    appearance: str
    succeeded: bool
    observations: list[str] = field(default_factory=list)
    verdict: str = ""


def _has(names: set[str], *needles: str) -> bool:
    """Whether every needle appears somewhere in the ingredient names."""
    return all(any(needle in n for n in names) for needle in needles)


# Recognised combinations, most specific first. Each yields a characteristic
# product rather than a generic mixture.
def predict(ingredients: list[tuple[str, float, str]], warnings: list[str]) -> Outcome:
    """Predict what a formulation produces.

    `ingredients` is (name, amount, unit). `warnings` comes from the safety
    check, so a dangerous mix is described as what it would actually do.
    """
    names = {n.lower() for n, _, _ in ingredients}

    # --- dangerous combinations: describe the consequence, never the method
    danger = [w for w in warnings if w.startswith("[DANGER]")]
    if danger:
        if _has(names, "hypochlorite") or _has(names, "bleach"):
            if any("ammonia" in n for n in names):
                return Outcome(
                    product="chloramine gas",
                    appearance="no visible change until the fumes reach you",
                    succeeded=False,
                    observations=[
                        "Chloramine is heavier than air and collects at floor level.",
                        "It attacks the eyes and airway; there is no safe amount indoors.",
                        "This is the most common serious accident in domestic chemistry.",
                    ],
                    verdict="NOT RUN. This mixture produces a toxic gas.",
                )
            return Outcome(
                product="chlorine gas",
                appearance="pale green fumes off the surface",
                succeeded=False,
                observations=[
                    "Chlorine is released immediately and continuously while both are present.",
                    "Damage to the airway can continue for hours after exposure stops.",
                ],
                verdict="NOT RUN. This mixture produces a toxic gas.",
            )
        return Outcome(
            product="an unsafe mixture",
            appearance="not attempted",
            succeeded=False,
            observations=[w[len("[DANGER] "):] for w in danger],
            verdict="NOT RUN. Change the formulation.",
        )

    # --- known, characteristic results
    if _has(names, "pva") and _has(names, "borax"):
        return Outcome(
            product="cross-linked PVA polymer",
            appearance="translucent, stringy, holds its shape briefly then flows",
            succeeded=True,
            observations=[
                "The mixture thickens within seconds of the borate going in.",
                "Borate ions bridge the polymer chains; that bridging is what makes it stringy.",
                "Too much borax gives a rubbery lump, too little stays runny.",
            ],
            verdict="Worked. Pull it slowly and it strings; pull it fast and it snaps.",
        )

    if _has(names, "alginate") and _has(names, "calcium"):
        return Outcome(
            product="alginate spheres",
            appearance="soft beads with a liquid centre",
            succeeded=True,
            observations=["Calcium ions set the alginate skin on contact, from the outside in."],
            verdict="Worked. Lift them out within a minute or they set through.",
        )

    if _has(names, "cornstarch") and _has(names, "water"):
        return Outcome(
            product="a shear-thickening suspension",
            appearance="pours like cream, resists a sudden blow",
            succeeded=True,
            observations=["Not a reaction - the particles jam under sudden stress and release after."],
            verdict="Worked. Hit it and it is solid; rest a finger on it and it swallows it.",
        )

    if any("bicarbonate" in n or "baking soda" in n for n in names) and any(
        "acid" in n or "vinegar" in n for n in names
    ):
        return Outcome(
            product="carbon dioxide, water and a salt",
            appearance="vigorous fizzing that subsides",
            succeeded=True,
            observations=[
                "Fizzing stops when whichever runs out first is consumed.",
                "The vessel gets slightly colder; this one takes heat in.",
            ],
            verdict="Worked. Do it in something with room, or it climbs out.",
        )

    acids = [n for n in names if "acid" in n]
    bases = [n for n in names if any(b in n for b in ("hydroxide", "ammonia", "lye", "caustic"))]
    if acids and bases:
        return Outcome(
            product="a salt solution, plus heat",
            appearance="clear, noticeably warm",
            succeeded=True,
            observations=[
                "Neutralisation releases real heat - enough to boil and spit if rushed.",
                "Add acid to water, never water to acid, and go slowly.",
            ],
            verdict="Worked, if it stayed cool enough to control.",
        )

    coloured = [
        n for n in names
        if any(salt in n for salt in ("sulfate", "chloride", "permanganate", "dichromate", "nitrate"))
    ]
    solvent = [n for n in names if "water" in n or "alcohol" in n or "ethanol" in n]
    if coloured and solvent:
        return Outcome(
            product=f"an aqueous solution of {coloured[0]}",
            appearance="clear and strongly coloured once fully dissolved",
            succeeded=True,
            observations=[
                "Colour deepens as it dissolves and stops changing when it is saturated.",
                "Undissolved solid on the bottom means it has taken all it can hold.",
            ],
            verdict="Worked. Stir until no crystals remain.",
        )

    # --- no recognised reaction: say so rather than invent one
    listed = ", ".join(sorted(names))
    return Outcome(
        product="a mixture, not a reaction",
        appearance="whatever the components look like combined",
        succeeded=True,
        observations=[
            f"No characteristic reaction is known here for: {listed}.",
            "Most likely these dissolve or suspend without chemically changing.",
        ],
        verdict="Ran without incident. No recognised reaction to report.",
    )
