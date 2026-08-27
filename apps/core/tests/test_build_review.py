"""Tests for reading a build before it is made.

The workshop could always answer "do I have the parts". This answers "is this
the right thing to make it out of" — the question that decides whether a
bracket holds or a housing sags in a hot car.

Two things carry the weight here: that it notices what a person would notice,
and that it says nothing about parts it could not read rather than inventing a
verdict for them.
"""

from __future__ import annotations

import pytest
from mcp_workshop.review import identify, render, review, suggest


def parts(*names: str) -> list[dict]:
    return [{"name": n} for n in names]


# --------------------------------------------------------------- reading


@pytest.mark.parametrize(
    "part,expected",
    [
        ("aluminium 6061 bracket", "aluminium 6061-T6"),
        ("PLA housing", "PLA"),
        ("delrin gear", "POM delrin"),
        ("304 stainless pin", "steel 304 stainless"),
        ("teflon washer", "PTFE teflon"),
    ],
)
def test_a_material_is_read_out_of_the_part_name(part, expected):
    found = identify(part)
    assert found is not None and found.name == expected


def test_the_longest_match_wins():
    # "aluminium 6061 bracket" must not stop at the first aluminium in the
    # table — the temper is the part that matters.
    assert identify("aluminium 6061 bracket").name == "aluminium 6061-T6"


def test_a_part_that_names_no_material_is_left_alone():
    assert identify("M3 bolt") is None
    assert identify("widget") is None


def test_unreadable_parts_are_reported_rather_than_guessed():
    result = review(parts("M3 bolt", "PLA housing"))
    assert "M3 bolt" in result.unknown
    assert "PLA housing" in result.identified


# ------------------------------------------------------------ noticing


def test_a_material_too_soft_for_the_temperature_is_a_problem():
    result = review(parts("PLA housing"), service_temp=150)
    assert any(f.severity == "problem" and "PLA" in f.message for f in result.findings)


def test_a_thin_temperature_margin_is_worth_a_look_not_a_problem():
    # 6061 is good to 170°C. At 150 it works, but there is nothing spare.
    result = review(parts("aluminium 6061 bracket"), service_temp=150)
    assert [f.severity for f in result.findings] == ["watch"]


def test_a_comfortable_margin_says_nothing():
    result = review(parts("aluminium 6061 bracket"), service_temp=20)
    assert result.findings == []


def test_a_galvanic_pair_is_caught_across_parts():
    # The fault is between two parts, not in either of them.
    result = review(parts("aluminium 6061 bracket", "steel 304 stainless pin"))
    assert any("galvanic" in f.message for f in result.problems)


def test_the_same_material_twice_is_not_a_pairing_problem():
    result = review(parts("PLA housing", "PLA lid"))
    assert result.problems == []


def test_nothing_is_checked_without_conditions_except_pairs():
    # Given no temperature and no load, the pair check is still the finding
    # that costs the most to discover after assembly.
    result = review(parts("aluminium bracket", "steel pin"))
    assert result.problems


def test_an_empty_build_reviews_cleanly():
    assert review([]).findings == []
    assert review([{"name": ""}]).identified == {}


# ---------------------------------------------------------- suggesting


def test_a_replacement_stays_in_the_same_family():
    # Answering "PLA will not survive 150°C" with "use cast iron" is true and
    # useless. Somebody printing a housing wants a filament.
    options = suggest("PLA", service_temp=150)
    assert options
    assert all(o.family == "thermoplastic" for o in options)


def test_a_replacement_actually_meets_the_temperature():
    for option in suggest("PLA", service_temp=150):
        assert option.max_service >= 150


def test_a_replacement_is_never_the_thing_being_replaced():
    assert all(o.name != "PLA" for o in suggest("PLA", service_temp=90))


def test_widening_beyond_the_family_stays_sane_on_weight():
    # When no plastic survives, going to metal is fair — going to lead is not.
    for option in suggest("PLA", service_temp=300):
        assert option.density <= 1240 * 3.5


def test_an_unknown_material_suggests_nothing():
    assert suggest("unobtainium") == []


# ------------------------------------------------------------ reporting


def test_the_report_separates_problems_from_things_worth_watching():
    result = review(
        parts("PLA housing", "aluminium 6061 bracket", "M3 bolt"), service_temp=150
    )
    text = render(result, service_temp=150)
    assert "Problems:" in text
    assert "Worth a look:" in text
    assert "Not checked:" in text


def test_the_report_says_what_it_checked_against():
    text = render(review(parts("PLA housing"), service_temp=60), service_temp=60)
    assert "60°C" in text


def test_a_clean_build_says_so_rather_than_going_quiet():
    text = render(review(parts("PLA housing")), service_temp=0)
    assert "Nothing stands out" in text


def test_a_build_naming_no_materials_says_that_plainly():
    text = render(review(parts("widget", "thing")))
    assert "No part name named a material" in text
