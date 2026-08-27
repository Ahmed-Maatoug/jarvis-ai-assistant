"""Tests for checking a set of parts before assembling them.

auto_assemble is the right feedback once the parts are correct: it works, or it
names what it could not attach. While the parts are being designed that is the
wrong shape — it says the fourth part failed without saying its hole is 5.2mm
and the pin is 6mm.

So what is tested here is the diagnosis, not the arithmetic. A near miss and a
wrong anchor kind have to read differently, because they are fixed differently.
"""

from __future__ import annotations

import json

import pytest
from mcp_assembly import fit as F


@pytest.fixture
def designs(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "DESIGNS", tmp_path)

    def build(name: str, anchors: list[dict] | None):
        payload = {"name": name}
        if anchors is not None:
            payload["anchors"] = anchors
        (tmp_path / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")

    return build


def anchor(name, kind, size, pos=(0, 0, 0), normal=(0, 0, 1)):
    return {"name": name, "kind": kind, "size": size, "pos": list(pos), "normal": list(normal)}


# --------------------------------------------------------------- mating


def test_a_pin_and_a_hole_of_the_same_size_close(designs):
    designs("screw", [anchor("shank", "pin", 3.0)])
    designs("plate", [anchor("hole", "hole", 3.0)])
    result = F.check(["screw", "plate"])
    assert len(result.mates) == 1
    assert result.ok


def test_a_face_seats_on_a_face(designs):
    designs("a", [anchor("top", "face", 20.0)])
    designs("b", [anchor("bottom", "face", 20.0)])
    assert F.check(["a", "b"]).mates


def test_two_pins_do_not_mate(designs):
    # Complementary kinds only. Two pins are not a joint however well sized.
    designs("a", [anchor("p", "pin", 3.0)])
    designs("b", [anchor("q", "pin", 3.0)])
    result = F.check(["a", "b"])
    assert result.mates == []
    assert not result.ok


# ------------------------------------------------------------ near misses


def test_a_size_mismatch_is_reported_with_the_numbers(designs):
    # This is the whole point: not "it failed" but "5mm against 3mm".
    designs("screw", [anchor("shank", "pin", 3.0)])
    designs("plate", [anchor("hole", "hole", 5.0)])
    result = F.check(["screw", "plate"])
    assert result.mates == []
    assert len(result.near) == 1
    assert result.near[0].gap == pytest.approx(2.0)
    text = F.render(result)
    assert "3mm" in text and "5mm" in text


def test_a_wildly_wrong_size_is_not_called_nearly(designs):
    # A 3mm pin does not nearly fit a 20mm bore, and saying so would be noise.
    designs("screw", [anchor("shank", "pin", 3.0)])
    designs("hub", [anchor("bore", "hole", 20.0)])
    result = F.check(["screw", "hub"])
    assert result.near == []


def test_a_fit_inside_tolerance_mates_rather_than_nearly(designs):
    designs("screw", [anchor("shank", "pin", 3.0)])
    designs("plate", [anchor("hole", "hole", 3.2)])
    assert F.check(["screw", "plate"]).mates


# ----------------------------------------------------------- what is wrong


def test_a_part_whose_anchors_match_nothing_is_named(designs):
    designs("screw", [anchor("shank", "pin", 3.0)])
    designs("nut", [anchor("thread", "hole", 3.0)])
    designs("lonely", [anchor("tab", "tab", 8.0)])
    result = F.check(["screw", "nut", "lonely"])
    assert result.unattached == ["lonely"]
    assert not result.ok


def test_a_part_built_without_anchors_is_distinguished_from_one_not_built(designs):
    designs("shape", [])
    result = F.check(["shape", "ghost"])
    assert result.no_anchors == ["shape"]
    assert result.missing == ["ghost"]


def test_the_report_tells_you_what_to_do_about_each_case(designs):
    designs("shape", [])
    text = F.render(F.check(["shape", "ghost"]))
    assert "Rebuild with anchors" in text
    assert "Not built at all" in text


def test_nothing_mating_says_so_plainly(designs):
    designs("a", [anchor("p", "pin", 3.0)])
    designs("b", [anchor("q", "pin", 3.0)])
    assert "Nothing would hold together" in F.render(F.check(["a", "b"]))


def test_a_ready_set_says_it_is_ready(designs):
    designs("screw", [anchor("shank", "pin", 3.0)])
    designs("nut", [anchor("thread", "hole", 3.0)])
    assert "Ready to assemble" in F.render(F.check(["screw", "nut"]))


def test_a_corrupt_design_reads_as_not_built(designs, tmp_path):
    (tmp_path / "broken.json").write_text("{oops", encoding="utf-8")
    assert F.check(["broken", "other"]).missing == ["broken", "other"]


# ------------------------------------------------------- real hardware


def test_generated_hardware_mates_the_way_it_physically_would(designs):
    # An 8mm rod belongs in a 608 bearing. If the generated anchors do not say
    # so, nothing built from the hardware library will ever assemble.
    from mcp_cad.hardware import make

    for designation in ("smooth rod 8mm", "608 bearing"):
        part = make(designation)
        designs(part.name, [a.as_dict() for a in part.anchors])

    result = F.check(["rod-8mm", "608-bearing"])
    assert result.mates, "an 8mm rod should go into a 608 bearing"
