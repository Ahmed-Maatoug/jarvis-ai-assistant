"""Tests for sending a workshop bench to the assembly.

Chemistry has had a "send to lab" button since it was built. The workshop had
no equivalent, so the bench and the assembler were two places you walked
between by voice.

The gap is real, though: a chemistry canvas already holds everything a
procedure needs, while a workshop part is a name on a flat bench and the
assembler wants a solid with mating anchors. So what is under test here is
honesty — that parts which cannot go are named, with the reason, rather than
being quietly dropped or the whole thing failing.
"""

from __future__ import annotations

import json

import pytest
from jarvis_core.api import workshop_to_assembly as W


@pytest.fixture
def designs(tmp_path, monkeypatch):
    """A designs directory, so anchors can be arranged for a test."""
    monkeypatch.setattr(W, "DESIGNS", tmp_path)

    def build(name: str, anchors: int | None):
        if anchors is None:
            return  # never built
        payload = {"anchors": [{"id": f"a{i}"} for i in range(anchors)]}
        (tmp_path / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")

    return build


# ----------------------------------------------------------- anchor counting


def test_a_part_that_was_never_built_is_distinguished_from_one_without_anchors(designs):
    # These need different advice: build it, versus tell me where it joins.
    designs("bracket", 2)
    designs("plate", 0)
    assert W.anchors_for("bracket") == 2
    assert W.anchors_for("plate") == 0
    assert W.anchors_for("ghost") == -1


def test_a_corrupt_design_file_reads_as_not_built(designs, tmp_path):
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    assert W.anchors_for("broken") == -1


# --------------------------------------------------------------- sorting


def test_parts_are_split_by_why_they_can_or_cannot_go(designs):
    designs("bracket", 2)
    designs("plate", 0)
    sorted_parts = W.sort_parts(["bracket", "plate", "imaginary"])
    assert sorted_parts["ready"] == ["bracket"]
    assert sorted_parts["no_anchors"] == ["plate"]
    assert sorted_parts["not_built"] == ["imaginary"]


def test_nothing_is_silently_dropped(designs):
    designs("bracket", 1)
    names = ["bracket", "plate", "widget", "M3 bolt"]
    sorted_parts = W.sort_parts(names)
    total = sum(len(v) for v in sorted_parts.values())
    assert total == len(names)


def test_a_name_that_cannot_be_a_filename_is_not_treated_as_built(designs):
    # Slugging strips the spaces out of "M3 bolt"; the result must not
    # accidentally match some other design.
    assert W.sort_parts(["../../etc/passwd"])["not_built"] == ["../../etc/passwd"]


def test_an_empty_bench_sorts_to_nothing(designs):
    assert W.sort_parts([]) == {"ready": [], "no_anchors": [], "not_built": []}


# ------------------------------------------------------------- the parity

# The point of the button is that pressing it and saying it out loud do the
# same thing, the way the chemistry side already works.


def test_the_route_lives_under_the_workshop_prefix():
    assert W.router.prefix == "/api/workshop"


def test_both_a_check_and_an_action_exist():
    # The console asks whether the button should be live before offering it,
    # rather than letting someone press it and be told no.
    paths = {r.path for r in W.router.routes}
    assert "/api/workshop/projects/{pid}/assemble" in paths
    assert "/api/workshop/projects/{pid}/assemblable" in paths


# ------------------------------------------------- standard hardware

# The bench said "M3 bolts not built yet" and stopped, which sent someone off
# to model a screw that ISO specified decades ago. Standard hardware does not
# want designing; it wants looking up.


@pytest.mark.parametrize(
    "written,expected",
    [
        ("M3x12 socket cap screw", "m3x12-cap-screw"),
        ("M3×16 socket cap screw", "m3x16-cap-screw"),
        ("M2.5x8 cap screw", "m2.5x8-cap-screw"),
        ("M4 hex nut", "m4-hex-nut"),
        ("M5 washer", "m5-washer"),
        ("608 bearing", "608-bearing"),
        ("smooth rod 8mm", "rod-8mm"),
    ],
)
def test_hardware_is_recognised_however_it_is_written(written, expected):
    from mcp_cad.hardware import make

    part = make(written)
    assert part is not None and part.name == expected


def test_a_thread_size_is_not_truncated_at_the_decimal():
    # "M2.5x8" matched only the 2, which is a different screw and the kind of
    # wrong that assembles quietly.
    from mcp_cad.hardware import make

    assert make("M2.5x8 cap screw").anchors[0].size == 2.5


def test_a_screw_is_a_pin_so_it_goes_through_a_hole():
    from mcp_cad.hardware import make

    shank = make("M3x12 socket cap screw").anchors[0]
    assert shank.kind == "pin"
    assert shank.size == 3.0


def test_a_bearing_bore_is_a_hole_that_takes_its_shaft():
    from mcp_cad.hardware import make

    bore = next(a for a in make("608 bearing").anchors if a.name == "bore")
    assert bore.kind == "hole"
    assert bore.size == 8.0  # a 608 takes an 8mm shaft


def test_a_rod_matches_the_bearing_it_belongs_in():
    from mcp_cad.hardware import make

    rod = make("smooth rod 8mm")
    bearing = make("608 bearing")
    pin = rod.anchors[0]
    bore = next(a for a in bearing.anchors if a.name == "bore")
    assert pin.kind == "pin" and bore.kind == "hole"
    assert pin.size == bore.size


def test_something_that_needs_designing_is_refused_not_invented():
    # A made-up solid in an assembly is worse than an honest gap.
    from mcp_cad.hardware import make

    for described in ("phone stand", "web shooter frame", "widget", ""):
        assert make(described) is None


def test_bench_parts_are_looked_up_under_their_generated_name(designs):
    # "M3 bolts" is filed as m3x12-cap-screw, so the bench name alone would
    # never find it.
    designs("m3x12-cap-screw", 2)
    assert W.sort_parts(["M3 bolts"])["ready"] == ["m3x12-cap-screw"]
