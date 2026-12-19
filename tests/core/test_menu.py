"""Menu loading, validation and search."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.core.menu import Menu, MenuError
from tests.conftest import MENU_FILE


def _cat(cid: str, n: int, **item_overrides) -> dict:
    items = [{"code": f"{cid.upper()}-{i}", "name": f"Item {i}", "price": 100 + i,
              **item_overrides} for i in range(n)]
    return {"id": cid, "title": cid.title(), "items": items}


def test_sample_menu_loads() -> None:
    menu = Menu.load(MENU_FILE)
    assert menu.currency == "NPR"
    assert len(menu.version) == 8
    assert 20 <= len(menu.all_items()) <= 30
    momo = menu.get_category("momo")
    assert momo is not None and len(menu.available_items("momo")) <= 9
    assert menu.get_item("MOMO-CHK-STEAM").price == 220
    assert menu.get_item("NOPE") is None


def test_version_changes_with_content(tmp_path: Path) -> None:
    p = tmp_path / "m.yaml"
    p.write_text(yaml.safe_dump({"categories": [_cat("aa", 1)]}))
    v1 = Menu.load(p).version
    p.write_text(yaml.safe_dump({"categories": [_cat("aa", 2)]}))
    assert Menu.load(p).version != v1


def test_unavailable_items_hidden() -> None:
    menu = Menu.from_dict({"categories": [
        {"id": "aa", "title": "A", "items": [
            {"code": "A-1", "name": "One", "price": 100},
            {"code": "A-2", "name": "Two", "price": 100, "available": False}]},
        {"id": "bb", "title": "B", "items": [
            {"code": "B-1", "name": "Hidden", "price": 100, "available": False}]},
    ]})
    assert [i.code for i in menu.available_items("aa")] == ["A-1"]
    assert [c.id for c in menu.available_categories()] == ["aa"]
    assert "A-2" not in menu.prompt_block()
    assert menu.search("two") == [] or all(i.code != "A-2" for i, _ in menu.search("two"))


def test_unavailable_items_do_not_count_towards_limit() -> None:
    cat = _cat("aa", 12)
    for item in cat["items"][9:]:
        item["available"] = False
    Menu.from_dict({"categories": [cat]})


@pytest.mark.parametrize("data, message", [
    ({"categories": []}, "non-empty"),
    ([1, 2], "mapping"),
    ({"categories": [_cat(f"c{i}", 1) for i in range(10)]}, "at most 9 categories"),
    ({"categories": [_cat("aa", 10)]}, "at most 9 available"),
    ({"categories": [_cat("aa", 1), _cat("aa", 1)]}, "duplicate category"),
    ({"categories": [{"id": "Bad Id", "title": "x", "items": []}]}, "category id"),
    ({"categories": [{"id": "aa", "title": "x" * 21, "items": []}]}, "title"),
    ({"categories": [{"id": "aa", "title": "A", "items": [
        {"code": "lower", "name": "x", "price": 1}]}]}, "code"),
    ({"categories": [{"id": "aa", "title": "A", "items": [
        {"code": "A-1", "name": "x" * 25, "price": 1}]}]}, "name"),
    ({"categories": [{"id": "aa", "title": "A", "items": [
        {"code": "A-1", "name": "x", "price": 0}]}]}, "price"),
    ({"categories": [{"id": "aa", "title": "A", "items": [
        {"code": "A-1", "name": "x", "price": 10.5}]}]}, "price"),
    ({"categories": [{"id": "aa", "title": "A", "items": [
        {"code": "A-1", "name": "x", "price": 10, "description": "d" * 73}]}]}, "description"),
    ({"categories": [{"id": "aa", "title": "A", "items": [
        {"code": "A-1", "name": "x", "price": 10, "available": "yes"}]}]}, "true or false"),
    ({"categories": [{"id": "aa", "title": "A", "items": [
        {"code": "A-1", "name": "x", "price": 10}]},
        {"id": "bb", "title": "B", "items": [
            {"code": "A-1", "name": "y", "price": 10}]}]}, "duplicate item code"),
])
def test_validation_errors(data, message: str) -> None:
    with pytest.raises(MenuError, match=message):
        Menu.from_dict(data)


def test_load_errors(tmp_path: Path) -> None:
    with pytest.raises(MenuError, match="cannot read"):
        Menu.load(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("categories: [unclosed")
    with pytest.raises(MenuError, match="YAML"):
        Menu.load(bad)


@pytest.mark.parametrize("query, code", [
    ("chicken momo", "MOMO-CHK-STEAM"),
    ("2 chicken momo", "MOMO-CHK-STEAM"),
    ("jhol momo", "MOMO-CHK-JHOL"),
    ("buff c momo", "MOMO-BUFF-C"),
    ("chiya", "DRK-CHIYA"),
    ("coke", "DRK-COKE"),
    ("thukpa", "THUK-CHK"),
    ("sel roti", "NEW-SELROTI"),
    ("chowmin", "CHOW-CHK"),
    ("chiken momo", "MOMO-CHK-STEAM"),   # typo, difflib
])
def test_search_best_match(query: str, code: str) -> None:
    menu = Menu.load(MENU_FILE)
    results = menu.search(query)
    assert results, query
    assert results[0][0].code == code


def test_search_nothing_for_noise() -> None:
    menu = Menu.load(MENU_FILE)
    assert menu.search("") == []
    assert menu.search("zzzz qqqq") == []
    assert len(menu.search("momo", limit=3)) <= 3


def test_prompt_block_format() -> None:
    menu = Menu.load(MENU_FILE)
    line = next(ln for ln in menu.prompt_block().splitlines() if ln.startswith("MOMO-CHK-STEAM"))
    assert line.startswith("MOMO-CHK-STEAM | Chicken Steam Momo | Rs 220 | chicken momo")
