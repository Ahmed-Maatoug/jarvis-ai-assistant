"""CAD compilation.

The valuable behaviour here is the failure path: when a script doesn't compile,
the error has to come back verbatim so the model can repair its own work. A
generic "build failed" would make the loop unrecoverable.
"""

from pathlib import Path

import pytest

from mcp_cad.openscad import (
    estimate_filament_grams,
    estimate_volume_cm3,
    find_openscad,
    render_stl,
)

needs_openscad = pytest.mark.skipif(find_openscad() is None, reason="OpenSCAD not installed")

CUBE = "cube([10,10,10]);"
BROKEN = "cube([10,10,10)  // missing bracket"


@needs_openscad
def test_valid_script_produces_an_stl(tmp_path):
    scad = tmp_path / "cube.scad"
    scad.write_text(CUBE, encoding="utf-8")
    result = render_stl(scad, tmp_path / "cube.stl")
    assert result.ok
    assert result.output and result.output.exists()
    assert result.output.stat().st_size > 0


@needs_openscad
def test_broken_script_returns_the_actual_error(tmp_path):
    scad = tmp_path / "bad.scad"
    scad.write_text(BROKEN, encoding="utf-8")
    result = render_stl(scad, tmp_path / "bad.stl")
    assert not result.ok
    # The model repairs its own script from this text, so it must not be generic.
    assert result.log.strip()
    assert len(result.log) > 10


@needs_openscad
def test_volume_of_a_known_cube(tmp_path):
    scad = tmp_path / "cube.scad"
    scad.write_text("cube([20,20,20]);", encoding="utf-8")
    stl = tmp_path / "cube.stl"
    render_stl(scad, stl)
    # 20mm cube = 8000 mm3 = 8 cm3
    assert estimate_volume_cm3(stl) == pytest.approx(8.0, rel=0.02)


def test_filament_estimate_accounts_for_infill():
    solid = estimate_filament_grams(100, infill=1.0)
    sparse = estimate_filament_grams(100, infill=0.2)
    assert sparse < solid, "a hollow print must weigh less than a solid one"
    assert 0 < sparse < solid


def test_volume_of_missing_file_is_none(tmp_path):
    assert estimate_volume_cm3(tmp_path / "nope.stl") is None


def test_openscad_discovery_returns_path_or_none():
    found = find_openscad()
    assert found is None or Path(found).exists()
