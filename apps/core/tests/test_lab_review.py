"""Tests for reading a formulation against what is actually in it.

The lab already checked hazard classes against each other, which catches the
pairings and says nothing about the substances themselves. This adds the second
half: what each one is, from its published classification.

The thing under test is restraint. A safety report that flags everything is
read by nobody, so an unclassified substance must be reported as unclassified
and a harmless one must come back quiet.
"""

from __future__ import annotations

import pytest
from mcp_lab import safety_review as R


def fake(name, *, signal="", hazards=(), properties=None):
    """A substance as pubchem would have returned it."""
    from mcp_substances.pubchem import Substance

    return Substance(
        name=name, cid=1, formula="X",
        signal=signal, hazards=list(hazards),
        properties=dict(properties or {}),
    )


@pytest.fixture
def bench(monkeypatch):
    """A lookup table standing in for PubChem."""
    table: dict[str, object] = {}
    monkeypatch.setattr(R, "_look_up", lambda name: table.get(name.lower()))
    return table


# ------------------------------------------------------------- reading


def test_a_hazard_statement_becomes_something_a_person_can_act_on(bench):
    bench["acetone"] = fake("acetone", signal="Danger",
                            hazards=["H225: flammable", "H336: drowsiness"])
    note = R.note_for("acetone")
    assert note.known
    assert "may cause drowsiness or dizziness" in note.handling


def test_statements_that_only_affect_storage_are_left_out(bench):
    # H290 (corrosive to metals) matters for the shelf, not for the hands.
    bench["thing"] = fake("thing", hazards=["H290: corrosive to metals"])
    assert R.note_for("thing").handling == []


def test_the_physical_facts_that_decide_handling_are_carried(bench):
    bench["acetone"] = fake("acetone", hazards=["H225: flammable"],
                            properties={"Boiling Point": "56 °C", "Flash Point": "-20 °C"})
    note = R.note_for("acetone")
    assert "56" in note.volatile
    assert "-20" in note.flammable


def test_a_substance_pubchem_does_not_know_is_reported_as_unknown(bench):
    note = R.note_for("mystery goo")
    assert not note.known
    assert note.handling == []


# ------------------------------------------------------------ restraint


def test_an_unclassified_substance_is_named_as_such_not_as_safe(bench):
    # "No published classification" and "harmless" are different claims, and
    # only one of them is defensible.
    bench["water"] = fake("water")
    result = R.review(["water"])
    assert "water" in result.unclassified
    assert result.worst == "none"
    assert "not the same as safe" in R.render(result)


def test_a_harmless_formulation_does_not_manufacture_precautions(bench):
    bench["water"] = fake("water")
    bench["salt"] = fake("salt")
    assert R.review(["water", "salt"]).precautions == []


def test_something_fatal_is_called_serious(bench):
    bench["acid"] = fake("acid", signal="Danger", hazards=["H330: fatal if inhaled"])
    assert R.review(["acid"]).worst == "danger"


def test_a_mere_irritant_is_not_escalated_to_danger(bench):
    bench["mild"] = fake("mild", signal="Warning", hazards=["H319: eye irritation"])
    assert R.review(["mild"]).worst == "warning"


# ---------------------------------------------------------- precautions


def test_an_inhalation_hazard_asks_for_a_fume_hood(bench):
    bench["acid"] = fake("acid", signal="Danger", hazards=["H330: fatal if inhaled"])
    advice = " ".join(R.review(["acid"]).precautions).lower()
    assert "fume hood" in advice


def test_a_corrosive_asks_for_real_gloves_and_goggles(bench):
    bench["naoh"] = fake("naoh", signal="Danger", hazards=["H314: severe burns"])
    advice = " ".join(R.review(["naoh"]).precautions).lower()
    assert "gloves" in advice
    assert "goggles" in advice


def test_a_carcinogen_is_not_given_a_threshold(bench):
    bench["nasty"] = fake("nasty", signal="Danger", hazards=["H350: may cause cancer"])
    advice = " ".join(R.review(["nasty"]).precautions).lower()
    assert "no threshold" in advice


def test_the_same_advice_is_not_repeated_for_every_ingredient(bench):
    bench["a"] = fake("a", hazards=["H330: fatal if inhaled"])
    bench["b"] = fake("b", hazards=["H331: toxic if inhaled"])
    precautions = R.review(["a", "b"]).precautions
    assert len(precautions) == len(set(precautions))


# ------------------------------------------------------------ reporting


def test_the_report_names_each_substance_and_what_it_does(bench):
    bench["acetone"] = fake("acetone", signal="Danger", hazards=["H225: flammable"])
    text = R.render(R.review(["acetone"]))
    assert "acetone" in text
    assert "DANGER" in text


def test_an_empty_formulation_says_so(bench):
    assert "Nothing in the formulation" in R.render(R.review([]))


def test_a_substance_with_no_classification_says_that_in_its_own_line(bench):
    bench["odd"] = fake("odd")
    text = R.render(R.review(["odd"]))
    assert "no published GHS classification" in text
