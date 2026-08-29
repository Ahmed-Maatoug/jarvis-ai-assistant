"""Tests for noticing that a part is not the part that was asked for.

OpenSCAD does what the script says, not what it meant. A cut spanning the full
width instead of half deletes the whole shell and compiles perfectly — the
build reports success, an STL appears, and it assembles into a model with a
hole where the part should be. That happened, which is why this exists.

The hard case is the one fill ratio cannot see. When a cut removes most of a
part the bounding box shrinks with it, so the surviving fragment looks
perfectly reasonable on its own: the 62mm cuff reduced to its 10mm mounting
boss came out 78% solid. Only the script knows how big it was meant to be.
"""

from __future__ import annotations

import struct

import pytest
from mcp_cad.inspect import MIN_WALL_MM, Mesh, check, declared_size, read_mesh


def write_stl(path, triangles):
    """A binary STL of the given triangles."""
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
    """A closed box, as twelve triangles."""
    p = [(0, 0, 0), (sx, 0, 0), (sx, sy, 0), (0, sy, 0),
         (0, 0, sz), (sx, 0, sz), (sx, sy, sz), (0, sy, sz)]
    faces = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6),
        (1, 2, 6), (1, 6, 5), (0, 4, 7), (0, 7, 3),
    ]
    return [(p[i], p[j], p[k]) for i, j, k in faces]


def test_a_closed_box_measures_correctly(tmp_path):
    stl = write_stl(tmp_path / "box.stl", box(20, 10, 5))
    mesh = read_mesh(stl)
    assert mesh.volume_mm3 == pytest.approx(1000.0, rel=0.01)
    assert mesh.size == pytest.approx((20, 10, 5))
    assert mesh.watertight, "a closed box reported as having holes"


def test_a_solid_with_a_missing_face_is_not_watertight(tmp_path):
    # A slicer either refuses this or silently invents a repair, and the second
    # is worse because the print looks fine until it is not.
    triangles = box(20, 10, 5)[:-2]
    stl = write_stl(tmp_path / "open.stl", triangles)
    mesh = read_mesh(stl)
    assert not mesh.watertight
    assert mesh.open_edges > 0
    assert any("watertight" in p for p in check(stl).problems)


def test_vertices_that_disagree_in_the_last_bit_still_share_an_edge(tmp_path):
    # STL stores every corner independently as floats, so triangles meeting
    # along an edge rarely agree exactly. Comparing raw coordinates reports
    # every edge as open and calls every solid broken.
    stl = write_stl(tmp_path / "box.stl", box(20.0000001, 10, 5))
    assert read_mesh(stl).watertight


def test_an_empty_part_is_reported_rather_than_shipped(tmp_path):
    stl = write_stl(tmp_path / "empty.stl", [])
    report = check(stl)
    assert not report.ok
    assert any("empty" in p for p in report.problems)


def test_a_wall_too_thin_to_print_is_caught(tmp_path):
    stl = write_stl(tmp_path / "paper.stl", box(40, 40, 0.3))
    report = check(stl)
    assert any("wall" in p for p in report.problems), (
        f"a 0.3mm wall passed a {MIN_WALL_MM}mm minimum"
    )


def test_something_larger_than_the_bed_is_mentioned(tmp_path):
    stl = write_stl(tmp_path / "huge.stl", box(400, 30, 30))
    assert any("bed" in n for n in check(stl).notes)


def test_a_part_in_the_wrong_units_is_caught(tmp_path):
    stl = write_stl(tmp_path / "tiny.stl", box(0.06, 0.04, 0.02))
    assert any("units" in p for p in check(stl).problems)


# -- the failure fill ratio cannot see -------------------------------------


def test_the_largest_declared_dimension_is_read_from_the_script():
    scad = "$fn = 64;\ncuff_len = 70; outer_d = 62; wall = 3;\n"
    assert declared_size(scad) == 70.0


def test_rendering_settings_are_not_mistaken_for_dimensions():
    # $fn = 128 is a smoothness setting. Counting it would claim every part is
    # meant to be 128mm and warn about all of them.
    assert declared_size("$fn = 128;\nplate = 20;\n") == 20.0


def test_a_part_reduced_to_a_fragment_is_caught_even_though_it_looks_solid(tmp_path):
    """The bug this module exists for.

    The broken cuff was 35x10x10 and 78% of its own bounding box — a perfectly
    respectable cylinder. Nothing about the mesh alone says it is wrong. The
    script saying "70" while the result is 35 is the only evidence there is.
    """
    stl = write_stl(tmp_path / "fragment.stl", box(35, 10, 10))
    scad = "cuff_len = 70; outer_d = 62; wall = 3;\ndifference() { }"

    assert read_mesh(stl).fill > 0.5, "this fixture is meant to look dense"
    assert check(stl).ok, "without the script there is nothing to notice"

    report = check(stl, scad=scad)
    assert any("removed far more" in p for p in report.problems)


def test_a_part_that_matches_its_script_is_left_alone(tmp_path):
    stl = write_stl(tmp_path / "fine.stl", box(70, 40, 20))
    scad = "cuff_len = 70; outer_d = 62;\ndifference() { }"
    assert check(stl, scad=scad).ok


def test_a_block_is_only_suspicious_when_a_cut_was_asked_for(tmp_path):
    # A part meant to be solid is not a bug. Warning about it every time is how
    # a check gets ignored.
    stl = write_stl(tmp_path / "block.stl", box(20, 20, 20))
    assert check(stl, scad="cube([20,20,20]);").notes == []
    assert any("nothing was removed" in n
               for n in check(stl, scad="difference() { cube([20,20,20]); }").notes)


# -- anchors ----------------------------------------------------------------


def test_an_anchor_off_the_part_is_caught(tmp_path):
    # It still assembles — the solver cannot know it is wrong — and produces a
    # model with a part hanging in mid-air beside the thing it should bolt to.
    stl = write_stl(tmp_path / "box.stl", box(20, 10, 5))
    report = check(stl, anchors=[
        {"name": "floating", "kind": "pin", "pos": [200, 0, 0], "size": 5},
    ])
    assert any("outside the part" in p for p in report.problems)


def test_an_anchor_on_the_surface_is_accepted(tmp_path):
    stl = write_stl(tmp_path / "box.stl", box(20, 10, 5))
    report = check(stl, anchors=[
        {"name": "top", "kind": "hole", "pos": [10, 5, 5], "size": 3},
    ])
    assert report.ok


def test_an_anchor_just_proud_of_the_surface_is_tolerated(tmp_path):
    # Rounding and chamfers put a legitimate anchor slightly outside the box.
    stl = write_stl(tmp_path / "box.stl", box(20, 10, 5))
    report = check(stl, anchors=[
        {"name": "boss", "kind": "pin", "pos": [10, 5, 5.5], "size": 3},
    ])
    assert report.ok


def test_a_report_with_nothing_to_say_says_nothing(tmp_path):
    stl = write_stl(tmp_path / "box.stl", box(20, 10, 5))
    assert check(stl).text() == ""
