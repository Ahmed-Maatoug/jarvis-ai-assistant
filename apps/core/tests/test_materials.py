"""Inventory behaviour.

The interesting cases are the ones where being naive gives a useless answer:
running stock negative, and reporting "can't build" without saying what's short.
"""

import pytest

from mcp_materials.store import MaterialStore


@pytest.fixture
def store(tmp_path):
    return MaterialStore(str(tmp_path / "materials.db"))


def test_add_then_list(store):
    store.add("M3 bolts", 40, "pcs", "fasteners", location="drawer 2")
    items = store.list()
    assert len(items) == 1
    assert items[0]["name"] == "M3 bolts" and items[0]["quantity"] == 40


def test_adding_existing_material_restocks(store):
    store.add("solder", 1, "reel")
    msg = store.add("solder", 2, "reel")
    assert store.list()[0]["quantity"] == 3
    assert "1 -> 3" in msg


def test_names_are_case_insensitive(store):
    store.add("Copper Wire", 5, "m")
    store.add("copper wire", 5, "m")
    assert len(store.list()) == 1
    assert store.list()[0]["quantity"] == 10


def test_fractional_quantities_survive(store):
    # 2.5 metres of wire is a real quantity; rounding it would be wrong.
    store.add("22awg wire", 2.5, "m")
    store.consume("22awg wire", 0.75)
    assert store.list()[0]["quantity"] == pytest.approx(1.75)


def test_consume_reduces_stock(store):
    store.add("M3 bolts", 40, "pcs")
    store.consume("M3 bolts", 8, "robot arm")
    assert store.list()[0]["quantity"] == 32


def test_overconsumption_is_refused_and_reports_the_shortfall(store):
    store.add("M3 bolts", 5, "pcs")
    msg = store.consume("M3 bolts", 8)
    assert "short by 3" in msg
    assert store.list()[0]["quantity"] == 5, "stock must not go negative"


def test_consuming_unknown_material_is_reported(store):
    assert "no material" in store.consume("unobtainium", 1)


def test_find_matches_name_and_category(store):
    store.add("M3 bolts", 10, "pcs", "fasteners")
    assert store.find("bolt")[0]["name"] == "M3 bolts"
    assert store.find("fasten")[0]["name"] == "M3 bolts"
    assert store.find("zzz") == []


def test_can_build_confirms_when_stocked(store):
    store.add("M3 bolts", 20, "pcs")
    store.add("22awg wire", 3, "m")
    result = store.can_build({"M3 bolts": 8, "22awg wire": 1.5})
    assert result["can_build"] is True
    assert result["missing"] == []


def test_can_build_names_exactly_what_is_short(store):
    store.add("M3 bolts", 5, "pcs")
    result = store.can_build({"M3 bolts": 8, "servo": 2})
    assert result["can_build"] is False
    by_name = {m["name"]: m for m in result["missing"]}
    assert by_name["M3 bolts"]["short"] == 3
    assert by_name["servo"]["short"] == 2
    assert by_name["servo"]["have"] == 0


def test_stock_survives_a_new_store_instance(store, tmp_path):
    store.add("M3 bolts", 10, "pcs")
    assert MaterialStore(str(tmp_path / "materials.db")).list()[0]["quantity"] == 10


def test_remove(store):
    store.add("scrap", 1)
    assert "removed" in store.remove("scrap")
    assert store.list() == []
