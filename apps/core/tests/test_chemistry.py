"""Tests for the chemical shelf and the lab bench.

The incompatibility rules carry the weight here. A wrong assembly wastes
filament; a wrong formulation makes chloramine gas in a kitchen. So these check
that the known-dangerous pairs are caught, that an unknown substance is
reported as unknown rather than passed over, and that `make` refuses on danger
instead of asking whether you are sure.
"""

from __future__ import annotations

import pytest
from mcp_chemicals import hazards as H
from mcp_chemicals.store import ChemicalStore


# ---------------------------------------------------------------- classifying


@pytest.mark.parametrize(
    "name,expected",
    [
        ("sodium hypochlorite", H.OXIDISER),
        ("household bleach", H.OXIDISER),
        ("hydrogen peroxide", H.PEROXIDE),
        ("hydrochloric acid", H.ACID),
        ("sodium hydroxide", H.BASE),
        ("ammonia", H.BASE),
        ("acetone", H.FLAMMABLE),
        ("isopropyl alcohol", H.FLAMMABLE),
        ("potassium cyanide", H.TOXIC),
        ("sodium metal", H.WATER_REACTIVE),
        ("distilled water", H.INERT),
        ("borax", H.INERT),
    ],
)
def test_common_substances_are_classified(name, expected):
    assert H.classify(name) == expected


def test_nitric_acid_is_treated_as_an_oxidiser():
    # It is an acid, but its oxidising behaviour is the dangerous part, and the
    # oxidiser rules are the ones that need to fire.
    assert H.classify("nitric acid") == H.OXIDISER


def test_an_unrecognised_substance_is_unknown_not_safe():
    assert H.classify("zorblaxium tetrafluoride") == H.UNKNOWN


def test_classification_ignores_case_and_padding():
    assert H.classify("  SODIUM Hypochlorite  ") == H.OXIDISER


# ---------------------------------------------------------------- the rules


def test_bleach_and_ammonia_is_flagged_as_danger():
    problem = H.check_pair(H.OXIDISER, H.BASE)
    assert problem is not None
    assert problem.severity == "danger"
    assert "chloramine" in problem.what


def test_the_rules_are_symmetric():
    # Order of mention must never change the answer.
    assert H.check_pair(H.ACID, H.OXIDISER) == H.check_pair(H.OXIDISER, H.ACID)


@pytest.mark.parametrize(
    "a,b",
    [
        (H.OXIDISER, H.BASE),        # chloramine
        (H.OXIDISER, H.ACID),        # chlorine
        (H.OXIDISER, H.FLAMMABLE),   # ignition
        (H.WATER_REACTIVE, H.INERT), # alkali metal in water
        (H.PEROXIDE, H.FLAMMABLE),   # shock-sensitive
    ],
)
def test_the_serious_pairs_are_all_danger(a, b):
    problem = H.check_pair(a, b)
    assert problem is not None and problem.severity == "danger"


def test_acid_and_base_is_caution_not_danger():
    # Exothermic and worth respecting, but it is not in the same class as
    # generating a war gas, and crying danger at everything trains people to
    # ignore the word.
    assert H.check_pair(H.ACID, H.BASE).severity == "caution"


def test_acid_on_a_cyanide_salt_is_danger():
    # Substance-level, not class-level: it is the cyanide that matters.
    warnings = H.check_mixture(
        [("potassium cyanide", H.TOXIC), ("hydrochloric acid", H.ACID)]
    )
    assert any(w.startswith("[DANGER]") and "cyanide" in w for w in warnings)


def test_acid_on_a_sulfide_is_danger():
    warnings = H.check_mixture([("sodium sulfide", H.TOXIC), ("sulfuric acid", H.ACID)])
    assert any(w.startswith("[DANGER]") for w in warnings)


def test_acid_with_an_ordinary_toxic_salt_is_not_flagged():
    # Copper sulfate with hydrochloric acid evolves nothing dangerous. Flagging
    # it as lethal because both are "toxic + acid" is how a warning system
    # teaches people to stop reading it.
    assert H.check_mixture(
        [("copper(II) sulfate", H.TOXIC), ("hydrochloric acid", H.ACID)]
    ) == []


def test_unknowns_never_produce_a_pair_warning():
    assert H.check_pair(H.UNKNOWN, H.OXIDISER) is None


def test_inert_substances_do_not_warn():
    assert H.check_pair(H.INERT, H.INERT) is None


# ---------------------------------------------------------------- mixtures


def test_a_dangerous_mixture_is_reported():
    warnings = H.check_mixture([("bleach", H.OXIDISER), ("ammonia", H.BASE)])
    assert any(w.startswith("[DANGER]") for w in warnings)


def test_a_safe_mixture_is_silent():
    assert H.check_mixture([("PVA glue", H.INERT), ("water", H.INERT)]) == []


def test_unknown_substances_are_surfaced_not_ignored():
    # Silence would read as approval, which is the failure mode to avoid.
    warnings = H.check_mixture([("water", H.INERT), ("mystery goo", H.UNKNOWN)])
    assert any("UNKNOWN" in w and "mystery goo" in w for w in warnings)


def test_every_dangerous_pair_in_a_longer_list_is_found():
    warnings = H.check_mixture(
        [("bleach", H.OXIDISER), ("ammonia", H.BASE), ("acetone", H.FLAMMABLE)]
    )
    assert len([w for w in warnings if w.startswith("[DANGER]")]) >= 2


def test_storage_advice_exists_for_every_class():
    for hazard in H.ALL_CLASSES:
        assert H.storage_advice(hazard)


# ---------------------------------------------------------------- the shelf


@pytest.fixture
def shelf(tmp_path):
    return ChemicalStore(tmp_path / "chem.db")


def test_adding_classifies_automatically(shelf):
    item = shelf.add("sodium hypochlorite", 1000, "ml")
    assert item["hazard"] == H.OXIDISER


def test_an_explicit_hazard_wins_over_the_guess(shelf):
    assert shelf.add("mystery X", 100, "ml", hazard=H.TOXIC)["hazard"] == H.TOXIC


def test_adding_the_same_substance_tops_it_up(shelf):
    shelf.add("acetone", 500, "ml")
    assert shelf.add("acetone", 250, "ml")["quantity"] == 750


def test_names_are_matched_case_insensitively(shelf):
    shelf.add("Acetone", 500, "ml")
    assert shelf.get("acetone") is not None


def test_using_decrements_stock(shelf):
    shelf.add("ethanol", 1000, "ml")
    ok, message = shelf.use("ethanol", 250)
    assert ok and shelf.get("ethanol")["quantity"] == 750
    assert "750" in message


def test_stock_cannot_go_negative(shelf):
    # A shelf that lies about what is left is worse than no shelf.
    shelf.add("ethanol", 100, "ml")
    ok, message = shelf.use("ethanol", 500)
    assert not ok
    assert shelf.get("ethanol")["quantity"] == 100
    assert "only 100" in message


def test_using_something_absent_fails_clearly(shelf):
    ok, message = shelf.use("unobtainium", 1)
    assert not ok and "no unobtainium" in message


def test_movements_are_recorded(shelf):
    shelf.add("borax", 100, "g")
    shelf.use("borax", 20, "web fluid")
    reasons = [m["reason"] for m in shelf.movements("borax")]
    assert "web fluid" in reasons and "initial" in reasons


def test_have_reports_what_is_short(shelf):
    shelf.add("PVA glue", 50, "ml")
    ok, short = shelf.have([("PVA glue", 100), ("borax", 5)])
    assert not ok
    assert any("PVA glue" in s for s in short)
    assert any("borax" in s and "none" in s for s in short)


def test_have_passes_when_stock_is_sufficient(shelf):
    shelf.add("PVA glue", 500, "ml")
    assert shelf.have([("PVA glue", 100)]) == (True, [])


def test_search_finds_by_formula(shelf):
    shelf.add("hydrogen peroxide", 100, "ml", formula="H2O2")
    assert [c["name"] for c in shelf.find("H2O2")] == ["hydrogen peroxide"]


# ---------------------------------------------------------------- bench projects


@pytest.fixture
def bench(tmp_path):
    from mcp_chemicals.projects import ChemProjectStore

    return ChemProjectStore(tmp_path / "chem-projects.db")


def test_a_new_project_becomes_the_open_one(bench):
    bench.create("first")
    project = bench.create("second")
    assert bench.current()["id"] == project["id"]


def test_first_run_creates_a_project_rather_than_failing(bench):
    # The canvas must always have somewhere to put things.
    assert bench.current()["name"] == "Untitled mix"


def test_liquids_land_on_the_canvas_with_positions(bench):
    bench.create("mix")
    project = bench.add_liquid("distilled water", 200, "ml")
    entry = project["liquids"][0]
    assert entry["name"] == "distilled water"
    assert "x" in entry and "y" in entry


def test_adding_the_same_liquid_tops_it_up_rather_than_duplicating(bench):
    bench.create("mix")
    bench.add_liquid("ethanol", 100, "ml")
    project = bench.add_liquid("ethanol", 50, "ml")
    assert len(project["liquids"]) == 1
    assert project["liquids"][0]["amount"] == 150


def test_hazard_is_classified_when_not_given(bench):
    bench.create("mix")
    project = bench.add_liquid("sodium hypochlorite", 100, "ml")
    assert project["liquids"][0]["hazard"] == H.OXIDISER


def test_dragged_positions_survive_a_save(bench):
    bench.create("mix")
    project = bench.add_liquid("water", 100, "ml")
    moved = [{**project["liquids"][0], "x": 412, "y": 88}]
    bench.save(project["id"], liquids=moved)
    assert bench.get(project["id"])["liquids"][0]["x"] == 412


def test_removing_a_liquid(bench):
    bench.create("mix")
    bench.add_liquid("acetone", 50, "ml")
    assert "removed" in bench.remove_liquid("acetone")
    assert bench.current()["liquids"] == []


def test_removing_something_absent_says_so(bench):
    bench.create("mix")
    assert "not on the canvas" in bench.remove_liquid("unobtainium")


def test_the_canvas_is_checked_for_incompatibilities(bench):
    # The bench is where things are first put side by side, so it is where a
    # bad pairing should first be called out.
    bench.create("bad")
    bench.add_liquid("sodium hypochlorite", 100, "ml")
    bench.add_liquid("ammonia", 100, "ml")
    assert any(w.startswith("[DANGER]") for w in bench.warnings())


def test_a_safe_canvas_is_silent(bench):
    bench.create("fine")
    bench.add_liquid("distilled water", 100, "ml")
    bench.add_liquid("PVA glue", 100, "ml")
    assert bench.warnings() == []


def test_duplicating_copies_the_canvas(bench):
    bench.create("original")
    bench.add_liquid("borax", 10, "g")
    clone = bench.duplicate(bench.current()["id"], "copy")
    assert clone["name"] == "copy"
    assert len(clone["liquids"]) == 1


def test_deleting_a_project(bench):
    project = bench.create("doomed")
    assert bench.delete(project["id"]) == "deleted"
    assert bench.get(project["id"]) is None


# ---------------------------------------------------------------- outcomes


def test_pva_and_borax_is_recognised_as_slime():
    from mcp_lab.reactions import predict

    outcome = predict([("PVA glue", 100, "ml"), ("borax", 4, "g")], [])
    assert outcome.succeeded
    assert "polymer" in outcome.product


def test_acid_and_base_reports_heat():
    from mcp_lab.reactions import predict

    outcome = predict([("hydrochloric acid", 50, "ml"), ("sodium hydroxide", 20, "g")], [])
    assert outcome.succeeded and "heat" in outcome.product


def test_an_unrecognised_mixture_says_so_rather_than_inventing_a_product():
    # A made-up product name would be believed, which is worse than admitting
    # there is nothing characteristic to report.
    from mcp_lab.reactions import predict

    outcome = predict([("zorblaxium", 10, "ml"), ("water", 100, "ml")], [])
    assert "not a reaction" in outcome.product
    assert "No recognised reaction" in outcome.verdict


def test_a_dangerous_mixture_is_described_and_marked_not_run():
    from mcp_lab.reactions import predict

    outcome = predict(
        [("sodium hypochlorite", 50, "ml"), ("ammonia", 50, "ml")],
        ["[DANGER] sodium hypochlorite + ammonia: chloramine gas"],
    )
    assert not outcome.succeeded
    assert "chloramine" in outcome.product
    assert "NOT RUN" in outcome.verdict


def test_bleach_and_acid_is_identified_as_chlorine():
    from mcp_lab.reactions import predict

    outcome = predict(
        [("sodium hypochlorite", 50, "ml"), ("hydrochloric acid", 50, "ml")],
        ["[DANGER] hypochlorite with acid releases chlorine"],
    )
    assert not outcome.succeeded and "chlorine" in outcome.product


def test_a_coloured_salt_in_water_reports_a_solution():
    from mcp_lab.reactions import predict

    outcome = predict([("copper(II) sulfate", 40, "g"), ("distilled water", 200, "ml")], [])
    assert outcome.succeeded and "solution" in outcome.product


def test_sending_a_mix_twice_does_not_overwrite_the_first(tmp_path, monkeypatch):
    # A hand-written procedure must not be destroyed as a side effect of
    # generating a new one from a project of the same name.
    from mcp_lab import formulations as F

    monkeypatch.setattr(F, "LAB", tmp_path)
    assert F.unused_name("web-fluid") == "web-fluid"

    (tmp_path / "web-fluid.json").write_text("{}", encoding="utf-8")
    assert F.unused_name("web-fluid") == "web-fluid-2"

    (tmp_path / "web-fluid-2.json").write_text("{}", encoding="utf-8")
    assert F.unused_name("web-fluid") == "web-fluid-3"
