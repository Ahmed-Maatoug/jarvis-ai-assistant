"""Tests for printing a part successfully rather than merely modelling one.

Two things decide whether a geometrically perfect model survives contact with a
printer, and neither is visible in the mesh on its own:

Which way up it goes. Overhangs droop, so the same part can need scaffolding
through its middle one way round and none the other. A slicer will not make
that choice for you.

How much gap to leave where parts meet. The carousel in the web shooter was
modelled 1mm under its bore, which reads as sensible and is about twice what a
rotating fit wants. Nothing anywhere said so until this existed.
"""

from __future__ import annotations

import struct

import pytest
from mcp_cad.fits import FITS, clearance_for, describe, hole_for, pin_for
from mcp_cad.printing import MIN_BED_MM2, advise, assess
from mcp_cad.inspect import read_mesh


def write_stl(path, triangles):
    with open(path, "wb") as fh:
        fh.write(b"\0" * 80)
        fh.write(struct.pack("<I", len(triangles)))
        for a, b, c in triangles:
            fh.write(struct.pack("<3f", 0.0, 0.0, 0.0))
            for point in (a, b, c):
                fh.write(struct.pack("<3f", *point))
            fh.write(b"\0\0")
    return path


def box(sx, sy, sz):
    p = [(0, 0, 0), (sx, 0, 0), (sx, sy, 0), (0, sy, 0),
         (0, 0, sz), (sx, 0, sz), (sx, sy, sz), (0, sy, sz)]
    faces = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6),
        (1, 2, 6), (1, 6, 5), (0, 4, 7), (0, 7, 3),
    ]
    return [(p[i], p[j], p[k]) for i, j, k in faces]


# -- the mesh keeps both a count and its faces ------------------------------


def test_the_face_count_and_the_faces_are_separate_fields(tmp_path):
    """They were briefly both called `triangles`.

    Two fields sharing a name leaves you with whichever was declared last, and
    everything reading the other one breaks quietly.
    """
    stl = write_stl(tmp_path / "b.stl", box(10, 10, 10))
    mesh = read_mesh(stl, keep_triangles=True)
    assert mesh.triangles == 12
    assert len(mesh.faces) == 12


def test_faces_are_not_kept_unless_asked_for(tmp_path):
    stl = write_stl(tmp_path / "b.stl", box(10, 10, 10))
    assert read_mesh(stl).faces == []


# -- orientation ------------------------------------------------------------


def test_a_cube_has_no_overhang_whichever_way_up_it_is(tmp_path):
    stl = write_stl(tmp_path / "c.stl", box(20, 20, 20))
    for standing in advise(stl).options:
        assert standing.overhang_mm2 == pytest.approx(0.0, abs=0.01)


def test_a_flat_bottom_counts_as_sitting_on_the_bed(tmp_path):
    stl = write_stl(tmp_path / "c.stl", box(20, 10, 5))
    mesh = read_mesh(stl, keep_triangles=True)
    standing = assess(mesh.faces, (0.0, 0.0, 1.0), "as modelled")
    assert standing.bed_mm2 == pytest.approx(200.0, rel=0.01)
    assert standing.height_mm == pytest.approx(5.0)


def test_a_tall_thin_part_is_advised_to_lie_down(tmp_path):
    """No overhang either way, and standing up is still wrong.

    It is 120mm tall on a 100mm² footprint, which comes off the bed halfway
    through. Reporting "no supports needed" and stopping hid exactly this.
    """
    stl = write_stl(tmp_path / "t.stl", box(10, 10, 120))
    advice = advise(stl)
    assert advice.best.name != "as modelled"
    assert advice.best.height_mm < advice.current.height_mm
    assert "Print it" in advice.text()


def test_a_part_too_small_to_stay_down_any_way_up_is_told_to_use_a_brim(tmp_path):
    """A brim is the last resort, not the first suggestion.

    A tall part on a small footprint does not need one — it needs turning over,
    which is what the advice says. Only a part that is small in every direction
    has no orientation that helps.
    """
    stl = write_stl(tmp_path / "s.stl", box(6, 6, 6))
    advice = advise(stl)
    assert advice.best.bed_mm2 < MIN_BED_MM2
    assert "brim" in advice.text()


def test_a_tall_part_is_turned_over_rather_than_given_a_brim(tmp_path):
    # Reorienting actually fixes it; a brim only papers over it.
    stl = write_stl(tmp_path / "s.stl", box(5, 5, 40))
    advice = advise(stl)
    assert advice.current.bed_mm2 < MIN_BED_MM2, "this fixture should be unstable upright"
    assert advice.best.sticks_down
    assert "brim" not in advice.text()


def test_a_well_proportioned_part_is_left_alone(tmp_path):
    stl = write_stl(tmp_path / "w.stl", box(40, 40, 6))
    advice = advise(stl)
    assert advice.best.name == "as modelled"
    assert "brim" not in advice.text()


def test_advice_on_a_file_that_is_not_there_says_nothing(tmp_path):
    assert advise(tmp_path / "absent.stl").text() == ""


# -- fits -------------------------------------------------------------------


def test_the_carousel_gap_is_named_as_too_loose():
    """The bug this table exists for: 18mm drum in a 19mm bore."""
    said = describe(19.0, 18.0)
    assert "loose" in said or "rattle" in said
    assert "free running" not in said.split(".")[0]


def test_the_corrected_carousel_gap_is_a_running_fit():
    assert "free running" in describe(19.0, 18.5)


def test_equal_diameters_are_a_press_fit():
    assert "press" in describe(8.0, 8.0)


def test_a_pin_larger_than_its_hole_is_refused_as_impossible():
    said = describe(8.0, 9.0)
    assert "interference" in said
    assert "not go together" in said


def test_a_wildly_oversized_hole_is_called_what_it_is():
    assert "rattle" in describe(22.0, 8.0)


def test_hole_and_pin_are_inverses_of_each_other():
    for fit in FITS:
        hole = hole_for(10.0, fit.name)
        assert pin_for(hole, fit.name) == pytest.approx(10.0, abs=0.02)


def test_clearance_grows_with_size():
    # The same proportional shrinkage is more absolute millimetres on a big
    # bore than a small pin.
    assert clearance_for("free running", 50) > clearance_for("free running", 10)


def test_a_press_fit_stays_at_zero_whatever_the_size():
    # Scaling an interference fit with diameter would turn a 50mm press fit
    # into something that cannot be assembled at all.
    assert clearance_for("press", 5) == 0.0
    assert clearance_for("press", 80) == 0.0


def test_an_unknown_fit_name_falls_back_to_something_sensible():
    assert clearance_for("nonsense", 10) == clearance_for("snug", 10)


def test_asking_for_an_intent_says_what_to_change():
    from mcp_cad.fits import advise as fit_advise

    said = fit_advise(19.0, 18.0, intent="free running")
    assert "18.50" in said


def test_a_fit_that_already_matches_the_intent_is_not_second_guessed():
    from mcp_cad.fits import advise as fit_advise

    said = fit_advise(19.0, 18.5, intent="free running")
    assert "make the hole" not in said
