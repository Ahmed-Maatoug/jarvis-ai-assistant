"""Tests for substance and material knowledge.

The chemistry half is fetched from PubChem, so the tests that matter are about
the plumbing around it — caching, the honest failure when a name is unknown,
and that nothing is ever invented. Network tests are skipped when offline
rather than failing, because a flaky connection is not a broken build.

The materials half is a curated table, so the tests are about the selection
logic and the internal consistency of the data. A table nobody checks drifts.
"""

from __future__ import annotations

import pytest
from mcp_substances import materials as M
from mcp_substances import pubchem as P


def online() -> bool:
    import httpx

    try:
        httpx.get("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/180/cids/JSON",
                  timeout=8.0)
        return True
    except Exception:  # noqa: BLE001
        return False


# ------------------------------------------------------------ the table


def test_every_material_has_plausible_physics():
    # A typo in a density or a modulus is invisible until something is sized
    # from it, so the whole table is swept for impossibilities.
    for m in M.ALL:
        # Foams are genuinely this light — EPS is 20 kg/m³. The bound exists to
        # catch a decimal point in the wrong place, not to exclude real
        # materials, so it sits just below the lightest thing that is solid.
        assert 10 < m.density < 25000, f"{m.name} density {m.density}"
        assert 0 < m.tensile < 5000, f"{m.name} tensile {m.tensile}"
        assert 0 < m.stiffness < 1000, f"{m.name} stiffness {m.stiffness}"
        # Strength and stiffness move together in rigid materials, so a wild
        # ratio there is a typo. Elastomers and foams are exempt because for
        # them it is not a typo but the entire point — rubber stretches
        # enormously before it breaks, and that is what makes it rubber.
        if m.family not in ("elastomer", "foam"):
            ratio = m.tensile / max(m.stiffness, 0.001)
            assert ratio < 2000, f"{m.name} is implausibly weak for its stiffness"
        assert m.yield_strength <= m.tensile * 1.05, f"{m.name} yields above its ultimate"
        assert m.max_service <= m.thermal_limit, f"{m.name} serves above its melting point"
        assert 1 <= m.workability <= 5, f"{m.name} workability {m.workability}"
        assert m.cost > 0, f"{m.name} is free"


def test_names_are_unique():
    names = [m.name.lower() for m in M.ALL]
    assert len(names) == len(set(names))


def test_every_material_says_how_it_joins():
    for m in M.ALL:
        assert m.joins.strip(), f"{m.name} does not say how to join it"
        assert m.notes.strip(), f"{m.name} has no note"


def test_the_families_cover_what_a_workshop_uses():
    families = {m.family for m in M.ALL}
    assert {"steel", "aluminium", "thermoplastic", "wood", "composite"} <= families


# ------------------------------------------------------------- finding


@pytest.mark.parametrize(
    "query,expected",
    [
        ("6061", "aluminium 6061-T6"),
        ("delrin", "POM delrin"),
        ("PLA", "PLA"),
        ("teflon", "PTFE teflon"),
        ("304 stainless", "steel 304 stainless"),
    ],
)
def test_materials_are_found_the_way_people_say_them(query, expected):
    found = M.find(query)
    assert found is not None and found.name == expected


def test_an_unknown_material_returns_nothing_rather_than_a_guess():
    assert M.find("unobtainium") is None


def test_an_empty_query_finds_nothing():
    assert M.find("") is None
    assert M.search("") == []


# ------------------------------------------------------------- choosing


def test_a_strength_requirement_is_respected():
    for m in M.choose(min_tensile=500):
        assert m.tensile >= 500


def test_light_prefers_strength_per_kilogram_not_raw_strength():
    # Steel is stronger than carbon fibre in absolute terms and much heavier.
    picks = M.choose(min_tensile=300, prefer="light")
    assert picks[0].specific_strength >= picks[-1].specific_strength


def test_cheap_really_is_cheapest_first():
    picks = M.choose(prefer="cheap")
    assert picks[0].cost <= picks[1].cost


def test_hot_prefers_service_temperature():
    picks = M.choose(prefer="hot")
    assert picks[0].max_service >= picks[1].max_service


def test_impossible_requirements_return_nothing_rather_than_a_compromise():
    # Silently relaxing a constraint is how someone builds a part that fails.
    assert M.choose(min_tensile=4000, max_cost=0.5) == []


def test_a_family_filter_narrows_to_that_family():
    for m in M.choose(family="aluminium"):
        assert "aluminium" in m.family


# ------------------------------------------------------------- joining


def test_galvanic_pairs_are_caught():
    assert "galvanic" in M.joining_warning("aluminium 6061-T6", "steel 304 stainless")


def test_the_warning_does_not_depend_on_the_order():
    a = M.joining_warning("aluminium 6061-T6", "steel 1018 mild")
    b = M.joining_warning("steel 1018 mild", "aluminium 6061-T6")
    assert a == b != ""


@pytest.mark.parametrize("plastic", ["PTFE", "PTFE teflon", "polypropylene", "HDPE"])
def test_the_plastics_nothing_bonds_to_are_flagged_against_anything(plastic):
    # These were silently passing as joinable because the table was written in
    # mixed case and the query arrives lowered.
    assert M.joining_warning(plastic, "steel 1018 mild")
    assert M.joining_warning("ABS", plastic)


def test_an_ordinary_pair_is_not_warned_about():
    assert M.joining_warning("PLA", "ABS") == ""


# ------------------------------------------------------------ chemistry


def test_an_empty_name_is_refused_without_a_request():
    with pytest.raises(P.NotFound):
        P.lookup("")


def test_nothing_is_returned_for_a_substance_that_was_never_fetched(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "CACHE", tmp_path / "empty.db")
    assert P.cached("acetone") is None


def test_a_looked_up_substance_survives_a_restart(tmp_path, monkeypatch):
    # The cache is what makes this work with the network unplugged.
    monkeypatch.setattr(P, "CACHE", tmp_path / "cache.db")
    made = P.Substance(name="acetone", cid=180, formula="C3H6O", weight="58.08")
    P.remember("acetone", made)
    again = P.cached("acetone")
    assert again is not None
    assert again.formula == "C3H6O"
    assert again.cid == 180


def test_the_summary_says_when_data_is_missing_rather_than_leaving_a_gap():
    # Silence about hazards reads as "no hazards", which is the dangerous
    # reading. It has to say it does not know.
    bare = P.Substance(name="mystery", cid=1)
    text = P.describe(bare)
    assert "No experimental properties" in text
    assert "not the same as safe" in text


@pytest.mark.skipif(not online(), reason="PubChem unreachable")
def test_a_real_lookup_brings_back_cited_data(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "CACHE", tmp_path / "live.db")
    acid = P.lookup("sulfuric acid")
    assert acid.formula == "H2O4S"
    assert acid.signal == "Danger"
    assert any("H314" in h for h in acid.hazards)  # severe skin burns


@pytest.mark.skipif(not online(), reason="PubChem unreachable")
def test_a_cas_number_works_as_a_name(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "CACHE", tmp_path / "cas.db")
    assert P.lookup("7664-93-9").formula == "H2O4S"


@pytest.mark.skipif(not online(), reason="PubChem unreachable")
def test_a_nonsense_name_is_refused_rather_than_invented(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "CACHE", tmp_path / "nope.db")
    with pytest.raises(P.NotFound):
        P.lookup("zzqqxx not a real compound")


# ------------------------------------------- GHS extends, it does not override

# GHS classifies harm to a person; the chemicals module classifies what may sit
# on a shelf beside what. They disagree, and when they do the curated answer is
# the one that keeps a cupboard safe.


def test_curation_wins_where_it_has_an_opinion():
    from mcp_chemicals.hazards import OXIDISER, PEROXIDE, classify

    # GHS calls both of these corrosive. Neither answer helps you store them.
    assert classify("hydrogen peroxide") == PEROXIDE
    assert classify("sodium hypochlorite") == OXIDISER


def test_ghs_covers_what_curation_never_listed():
    from mcp_chemicals.hazards import FLAMMABLE, classify_from_ghs

    assert classify_from_ghs(["H225: Highly flammable liquid and vapour"]) == FLAMMABLE


@pytest.mark.parametrize(
    "code,expected",
    [
        ("H271", "oxidiser"),
        ("H314", "corrosive"),
        ("H300", "toxic"),
        ("H226", "flammable"),
        ("H260", "water_reactive"),
        ("H242", "peroxide"),
    ],
)
def test_each_ghs_family_maps_somewhere_useful(code, expected):
    from mcp_chemicals.hazards import classify_from_ghs

    assert classify_from_ghs([f"{code}: something"]) == expected


def test_an_unmappable_statement_says_unknown_rather_than_guessing():
    from mcp_chemicals.hazards import UNKNOWN, classify_from_ghs

    assert classify_from_ghs(["H413: harmful to aquatic life"]) == UNKNOWN
    assert classify_from_ghs([]) == UNKNOWN


def test_classification_never_reaches_the_network():
    # An inventory listing calls this once per row. A lookup here would put a
    # web request behind every one of them.
    import inspect

    from mcp_chemicals import hazards

    source = inspect.getsource(hazards.classify)
    assert "cached" in source
    assert "lookup(" not in source


# ------------------------------------------- disagreeing reporting groups

# Water shaped this. PubChem repeats the GHS field once per reporting group and
# the groups disagree: 1866 of 1876 companies said not classified, ten said
# irritant, and because the percentage shown is the share *within* a group, the
# ten read as "100%". Scanning the record made water a skin and eye irritant —
# a false alarm in a safety tool, which teaches people to ignore the real ones.


def _record(*blocks: list[str]) -> dict:
    """A PUG-View record carrying one GHS field per block."""
    return {
        "Record": {
            "Section": [{
                "TOCHeading": "GHS Classification",
                "Information": [
                    {
                        "Name": "GHS Hazard Statements",
                        "Value": {"StringWithMarkup": [{"String": s} for s in block]},
                    }
                    for block in blocks
                ],
            }]
        }
    }


def test_a_dissenting_minority_does_not_classify_a_substance():
    s = P.Substance(name="water")
    P._read_ghs(_record(
        ["Not Classified",
         "Reported as not meeting GHS hazard criteria by 1866 of 1876 companies"],
        ["H315 (100%): Causes skin irritation",
         "H319 (100%): Causes serious eye irritation"],
        ["Not Classified", "Reported as not meeting GHS hazard criteria by 1 of 1 companies"],
    ), s)
    assert s.hazards == []
    assert s.signal == ""


def test_a_dissenting_minority_does_not_win_on_being_listed_last():
    # Order in the record must not decide the answer.
    s = P.Substance(name="water")
    P._read_ghs(_record(
        ["H315 (100%): Causes skin irritation"],
        ["Not Classified",
         "Reported as not meeting GHS hazard criteria by 1866 of 1876 companies"],
    ), s)
    assert s.hazards == []


def test_a_real_classification_still_lands():
    s = P.Substance(name="acetone")
    P._read_ghs(_record(
        ["H225: Highly Flammable liquid and vapor [Danger Flammable liquids]",
         "H319: Causes serious eye irritation [Warning Serious eye damage]"],
    ), s)
    assert any(h.startswith("H225") for h in s.hazards)
    assert s.signal == ""  # no Signal field in this stub


def test_the_majority_classifying_beats_a_minority_saying_otherwise():
    s = P.Substance(name="something")
    P._read_ghs(_record(
        ["H314: Causes severe skin burns",
         "Reported by 900 of 1000 companies"],
        ["Not Classified", "Reported as not meeting GHS hazard criteria by 100 of 1000 companies"],
    ), s)
    assert any(h.startswith("H314") for h in s.hazards)


def test_duplicate_codes_across_groups_are_reported_once():
    s = P.Substance(name="thing")
    P._read_ghs(_record(
        ["H225: Highly flammable"],
        ["H225: Highly flammable liquid and vapour"],
    ), s)
    assert len([h for h in s.hazards if h.startswith("H225")]) == 1


def test_danger_outranks_warning_when_sources_disagree():
    record = _record(["H314: Causes severe skin burns"])
    record["Record"]["Section"][0]["Information"].extend([
        {"Name": "Signal", "Value": {"StringWithMarkup": [{"String": "Warning"}]}},
        {"Name": "Signal", "Value": {"StringWithMarkup": [{"String": "Danger"}]}},
    ])
    s = P.Substance(name="thing")
    P._read_ghs(record, s)
    assert s.signal == "Danger"


def test_a_record_with_no_ghs_field_leaves_the_substance_unclassified():
    s = P.Substance(name="thing")
    P._read_ghs({"Record": {"Section": []}}, s)
    assert s.hazards == [] and s.signal == ""


@pytest.mark.skipif(not online(), reason="PubChem unreachable")
def test_water_is_not_reported_as_hazardous(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "CACHE", tmp_path / "water.db")
    water = P.lookup("water")
    assert water.hazards == []
    assert water.signal == ""


@pytest.mark.skipif(not online(), reason="PubChem unreachable")
def test_something_genuinely_flammable_still_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "CACHE", tmp_path / "eth.db")
    ethanol = P.lookup("ethanol")
    assert ethanol.signal == "Danger"
    assert any("H225" in h for h in ethanol.hazards)
