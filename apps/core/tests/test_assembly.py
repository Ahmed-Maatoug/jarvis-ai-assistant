"""Tests for the auto-mate solver.

The geometry is the part worth testing hard: a transform that is subtly wrong
still renders, still looks like an assembly, and is simply incorrect. So the
mating tests assert the two conditions that define a mate — the anchor points
coincide, and the normals oppose — rather than comparing matrices to constants.
"""

from __future__ import annotations

import json
import math

import pytest
from mcp_assembly.anchors import Anchor, compatible, load_anchors, save_anchors
from mcp_assembly.emit import assembly_scad, assembly_steps
from mcp_assembly.solve import (
    Placement,
    mat_apply,
    mate_transform,
    rotation_between,
    solve,
)


def _close(a, b, tol=1e-6):
    return all(abs(x - y) < tol for x, y in zip(a, b))


# ---------------------------------------------------------------- anchors


def test_anchor_normalizes_its_normal():
    a = Anchor("h", "hole", (0, 0, 0), (0, 0, 5))
    assert _close(a.normal, (0, 0, 1))


def test_zero_normal_falls_back_instead_of_nan():
    # A degenerate normal must not poison every downstream transform.
    a = Anchor("h", "hole", (0, 0, 0), (0, 0, 0))
    assert _close(a.normal, (0, 0, 1))


def test_unknown_kind_is_rejected():
    with pytest.raises(ValueError, match="unknown anchor kind"):
        Anchor("x", "weld", (0, 0, 0), (0, 0, 1))


@pytest.mark.parametrize(
    "kind_a,kind_b,size_a,size_b,expected",
    [
        ("hole", "pin", 3.0, 3.0, True),
        ("pin", "hole", 3.0, 3.2, True),      # clearance fit, intended
        ("hole", "pin", 3.0, 8.0, False),     # different feature entirely
        ("hole", "hole", 3.0, 3.0, False),    # like does not mate with like
        ("slot", "tab", 5.0, 5.0, True),
        ("face", "face", 0.0, 0.0, True),
        ("face", "pin", 0.0, 0.0, False),
    ],
)
def test_compatibility_rules(kind_a, kind_b, size_a, size_b, expected):
    a = Anchor("a", kind_a, (0, 0, 0), (0, 0, 1), size_a)
    b = Anchor("b", kind_b, (0, 0, 0), (0, 0, 1), size_b)
    assert compatible(a, b) is expected


def test_faces_mate_regardless_of_size():
    small = Anchor("s", "face", (0, 0, 0), (0, 0, 1), 10.0)
    large = Anchor("l", "face", (0, 0, 0), (0, 0, -1), 200.0)
    assert compatible(small, large)


def test_anchors_round_trip_through_metadata(tmp_path):
    meta = tmp_path / "part.json"
    meta.write_text(json.dumps({"name": "part", "notes": "keep me"}), encoding="utf-8")

    save_anchors(meta, [Anchor("h1", "hole", (1, 2, 3), (0, 0, 1), 3.0)])
    loaded = load_anchors(meta)

    assert len(loaded) == 1
    assert loaded[0].name == "h1"
    assert _close(loaded[0].pos, (1, 2, 3))
    # Existing metadata must survive — anchors are merged, not written over.
    assert json.loads(meta.read_text(encoding="utf-8"))["notes"] == "keep me"


def test_malformed_anchor_does_not_lose_the_good_ones(tmp_path):
    meta = tmp_path / "part.json"
    meta.write_text(
        json.dumps(
            {
                "anchors": [
                    {"name": "ok", "kind": "hole", "pos": [0, 0, 0], "normal": [0, 0, 1], "size": 3},
                    {"name": "broken", "kind": "hole"},
                ]
            }
        ),
        encoding="utf-8",
    )
    loaded = load_anchors(meta)
    assert [a.name for a in loaded] == ["ok"]


# ---------------------------------------------------------------- rotation


def test_rotation_to_itself_is_identity():
    r = rotation_between((0, 0, 1), (0, 0, 1))
    assert _close(mat_apply(r, (1, 2, 3)), (1, 2, 3))


def test_rotation_antiparallel_is_a_half_turn():
    # The degenerate Rodrigues case: cross product vanishes.
    r = rotation_between((0, 0, 1), (0, 0, -1))
    assert _close(mat_apply(r, (0, 0, 1)), (0, 0, -1))


def test_rotation_quarter_turn():
    r = rotation_between((1, 0, 0), (0, 1, 0))
    assert _close(mat_apply(r, (1, 0, 0)), (0, 1, 0))


def test_rotation_preserves_length():
    r = rotation_between((1, 0, 0), (0.3, 0.5, 0.81))
    out = mat_apply(r, (0, 0, 2))
    assert abs(math.sqrt(sum(v * v for v in out)) - 2.0) < 1e-6


# ---------------------------------------------------------------- mating


def test_mate_brings_points_together_and_opposes_normals():
    child = Anchor("pin", "pin", (0, 0, 0), (0, 0, 1), 3.0)
    parent = Anchor("hole", "hole", (10, 5, 2), (0, 0, 1), 3.0)

    rot, pos, _ = mate_transform(child, parent, ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (0, 0, 0))

    landed = tuple(a + b for a, b in zip(mat_apply(rot, child.pos), pos))
    assert _close(landed, parent.pos)

    # Normals must face into each other, otherwise the parts interpenetrate.
    assert _close(mat_apply(rot, child.normal), (0, 0, -1))


def test_mate_respects_an_already_rotated_parent():
    child = Anchor("pin", "pin", (0, 0, 0), (0, 0, 1), 3.0)
    parent = Anchor("hole", "hole", (0, 0, 0), (0, 0, 1), 3.0)
    parent_rot = rotation_between((0, 0, 1), (1, 0, 0))

    rot, pos, axis = mate_transform(child, parent, parent_rot, (5, 0, 0))

    assert _close(axis, (1, 0, 0))
    landed = tuple(a + b for a, b in zip(mat_apply(rot, child.pos), pos))
    assert _close(landed, (5, 0, 0))
    assert _close(mat_apply(rot, child.normal), (-1, 0, 0))


def test_mate_with_offset_child_anchor():
    # The anchor is not at the child's origin, so translation must account for
    # where the rotation moved it.
    child = Anchor("pin", "pin", (4, 0, 0), (0, 0, 1), 3.0)
    parent = Anchor("hole", "hole", (10, 10, 0), (0, 0, 1), 3.0)

    rot, pos, _ = mate_transform(child, parent, ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (0, 0, 0))
    landed = tuple(a + b for a, b in zip(mat_apply(rot, child.pos), pos))
    assert _close(landed, (10, 10, 0))


# ---------------------------------------------------------------- solving


def test_two_parts_assemble():
    parts = {
        "plate": [Anchor("h1", "hole", (0, 0, 5), (0, 0, 1), 3.0)],
        "peg": [Anchor("p1", "pin", (0, 0, 0), (0, 0, 1), 3.0)],
    }
    result = solve(parts, base="plate")

    assert [p.part for p in result.placements] == ["plate", "peg"]
    assert result.unplaced == []
    assert result.placements[1].mated_to == "plate"
    assert result.placements[1].via == "p1 -> h1"


def test_base_defaults_to_most_connected_part():
    parts = {
        "small": [Anchor("p", "pin", (0, 0, 0), (0, 0, 1), 3.0)],
        "hub": [
            Anchor("h1", "hole", (0, 0, 0), (0, 0, 1), 3.0),
            Anchor("h2", "hole", (10, 0, 0), (0, 0, 1), 3.0),
        ],
    }
    assert solve(parts).placements[0].part == "hub"


def test_incompatible_part_is_named_not_dropped():
    parts = {
        "plate": [Anchor("h1", "hole", (0, 0, 0), (0, 0, 1), 3.0)],
        "peg": [Anchor("p1", "pin", (0, 0, 0), (0, 0, 1), 3.0)],
        "orphan": [Anchor("h9", "hole", (0, 0, 0), (0, 0, 1), 99.0)],
    }
    result = solve(parts, base="plate")

    assert "orphan" in result.unplaced
    assert len(result.placements) == 2
    assert any("orphan" in n for n in result.notes)


def test_an_anchor_is_only_used_once():
    # One hole cannot hold two pins.
    parts = {
        "plate": [Anchor("h1", "hole", (0, 0, 0), (0, 0, 1), 3.0)],
        "peg_a": [Anchor("p", "pin", (0, 0, 0), (0, 0, 1), 3.0)],
        "peg_b": [Anchor("p", "pin", (0, 0, 0), (0, 0, 1), 3.0)],
    }
    result = solve(parts, base="plate")
    assert len(result.placements) == 2
    assert len(result.unplaced) == 1


def test_tighter_fit_wins_when_both_are_legal():
    parts = {
        "plate": [
            Anchor("loose", "hole", (0, 0, 0), (0, 0, 1), 3.6),
            Anchor("exact", "hole", (20, 0, 0), (0, 0, 1), 3.0),
        ],
        "peg": [Anchor("p", "pin", (0, 0, 0), (0, 0, 1), 3.0)],
    }
    result = solve(parts, base="plate")
    assert result.placements[1].via == "p -> exact"


def test_three_part_chain_places_all():
    parts = {
        "a": [Anchor("a1", "hole", (0, 0, 0), (0, 0, 1), 3.0)],
        "b": [
            Anchor("b1", "pin", (0, 0, 0), (0, 0, 1), 3.0),
            Anchor("b2", "hole", (0, 0, 10), (0, 0, 1), 5.0),
        ],
        "c": [Anchor("c1", "pin", (0, 0, 0), (0, 0, 1), 5.0)],
    }
    result = solve(parts, base="a")
    assert len(result.placements) == 3
    assert result.unplaced == []


def test_empty_input_is_handled():
    result = solve({})
    assert result.placements == []
    assert "no parts" in result.notes[0]


# ---------------------------------------------------------------- emit


def test_steps_read_as_instructions():
    parts = {
        "plate": [Anchor("h1", "hole", (0, 0, 0), (0, 0, 1), 3.0)],
        "peg": [Anchor("p1", "pin", (0, 0, 0), (0, 0, 1), 3.0)],
    }
    steps = assembly_steps(solve(parts, base="plate"))
    assert steps[0].startswith("1. Start with plate")
    assert "Attach peg to plate" in steps[1]


def test_unplaced_parts_appear_in_the_steps():
    parts = {
        "plate": [Anchor("h1", "hole", (0, 0, 0), (0, 0, 1), 3.0)],
        "orphan": [Anchor("h9", "hole", (0, 0, 0), (0, 0, 1), 99.0)],
    }
    steps = assembly_steps(solve(parts, base="plate"))
    assert any("orphan could not be placed" in s for s in steps)


def test_scad_imports_each_part_with_a_transform(tmp_path):
    parts = {
        "plate": [Anchor("h1", "hole", (0, 0, 0), (0, 0, 1), 3.0)],
        "peg": [Anchor("p1", "pin", (0, 0, 0), (0, 0, 1), 3.0)],
    }
    scad = assembly_scad(solve(parts, base="plate"), tmp_path)

    assert scad.count("multmatrix(") == 2
    assert scad.count("import(") == 2
    assert "plate.stl" in scad and "peg.stl" in scad
    assert "color(" in scad


def test_explode_offsets_only_mated_parts(tmp_path):
    parts = {
        "plate": [Anchor("h1", "hole", (0, 0, 0), (0, 0, 1), 3.0)],
        "peg": [Anchor("p1", "pin", (0, 0, 0), (0, 0, 1), 3.0)],
    }
    assembly = solve(parts, base="plate")

    assert "translate(" not in assembly_scad(assembly, tmp_path, explode=0)
    # The base stays put; only the attached part is pushed out.
    assert assembly_scad(assembly, tmp_path, explode=20).count("translate(") == 1


def test_scad_paths_are_posix_for_openscad(tmp_path):
    # OpenSCAD chokes on unescaped Windows backslashes inside import().
    parts = {"plate": [Anchor("h1", "hole", (0, 0, 0), (0, 0, 1), 3.0)]}
    scad = assembly_scad(solve(parts), tmp_path)
    assert "\\" not in scad


def test_placement_defaults_are_an_identity_at_the_origin():
    p = Placement(part="x")
    assert _close(p.pos, (0, 0, 0))
    assert _close(p.rot[0], (1, 0, 0))


# ---------------------------------------------------------------- rest api


@pytest.mark.asyncio
async def test_api_lists_and_loads_an_assembly(tmp_path, monkeypatch):
    from jarvis_core.api import assembly as api

    designs = tmp_path / "designs"
    assemblies = tmp_path / "assemblies"
    designs.mkdir()
    assemblies.mkdir()
    (designs / "plate.stl").write_bytes(b"solid x\nendsolid x\n")
    (assemblies / "rig.json").write_text(
        json.dumps(
            {
                "name": "rig",
                "parts": ["plate"],
                "steps": ["1. Start with plate."],
                "unplaced": [],
                "grams": 4.2,
                "built_at": "2026-08-24T00:00:00Z",
                "placements": [
                    {"part": "plate", "mated_to": None, "via": None,
                     "rot": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "pos": [0, 0, 0]}
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(api, "DESIGNS", designs)
    monkeypatch.setattr(api, "ASSEMBLIES", assemblies)

    rows = await api.list_assemblies()
    assert [r["name"] for r in rows] == ["rig"]

    data = await api.get_assembly("rig")
    assert data["has_transforms"] is True
    assert data["placements"][0]["mesh"] == "/api/assembly/part/plate"


@pytest.mark.asyncio
async def test_api_flags_assemblies_saved_before_transforms(tmp_path, monkeypatch):
    from jarvis_core.api import assembly as api

    assemblies = tmp_path / "assemblies"
    assemblies.mkdir()
    (assemblies / "old.json").write_text(
        json.dumps({"name": "old", "placements": [{"part": "a", "mated_to": None, "via": None}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(api, "ASSEMBLIES", assemblies)

    # Drawing these at the origin would silently show a wrong model.
    assert (await api.get_assembly("old"))["has_transforms"] is False


@pytest.mark.asyncio
async def test_api_refuses_to_serve_outside_the_data_dir(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from jarvis_core.api import assembly as api

    monkeypatch.setattr(api, "DESIGNS", tmp_path)
    for attempt in ("../../.env", r"..\..\.env", "../secrets"):
        with pytest.raises(HTTPException):
            await api.part_mesh(attempt)


@pytest.mark.asyncio
async def test_api_404s_on_unknown_assembly(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from jarvis_core.api import assembly as api

    monkeypatch.setattr(api, "ASSEMBLIES", tmp_path)
    with pytest.raises(HTTPException):
        await api.get_assembly("nope")


def test_tie_on_anchor_count_goes_to_the_first_part_named():
    # "Assemble the plate and the post" should start with the plate, not
    # whichever name sorts higher.
    parts = {
        "base-plate": [Anchor("top", "face", (0, 0, 5), (0, 0, 1))],
        "vertical-post": [Anchor("foot", "face", (0, 0, 0), (0, 0, -1))],
    }
    assert solve(parts).placements[0].part == "base-plate"

    # Reversing the request reverses the base, because order is the intent.
    flipped = {k: parts[k] for k in ("vertical-post", "base-plate")}
    assert solve(flipped).placements[0].part == "vertical-post"
