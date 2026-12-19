"""Cart operations, JSON round trip and pricing."""
from __future__ import annotations

import pytest

from app.config import Settings
from app.core.cart import MAX_LINES, MAX_QTY, Cart, CartFullError, delivery_fee
from app.core.menu import Menu
from tests.conftest import MENU_FILE


@pytest.fixture
def menu() -> Menu:
    return Menu.load(MENU_FILE)


def test_add_merges_and_clamps() -> None:
    cart = Cart()
    cart.add("A", 2)
    cart.add("A", 3)
    cart.add("B", 1)
    assert [(ln.code, ln.qty) for ln in cart.lines] == [("A", 5), ("B", 1)]
    cart.add("A", 50)
    assert cart.qty_of("A") == MAX_QTY
    cart.add("C", 0)
    assert cart.qty_of("C") == 0


def test_set_qty_replaces_and_zero_removes() -> None:
    cart = Cart()
    cart.add("A", 2)
    cart.set_qty("A", 7)
    assert cart.qty_of("A") == 7
    cart.set_qty("A", 0)
    assert cart.is_empty()
    cart.set_qty("B", 3)  # set on a missing line adds it
    assert cart.qty_of("B") == 3
    cart.remove("B")
    cart.remove("missing")
    assert cart.is_empty()


def test_max_lines() -> None:
    cart = Cart()
    for i in range(MAX_LINES):
        cart.add(f"C{i}", 1)
    with pytest.raises(CartFullError):
        cart.add("ONE-MORE", 1)
    cart.add("C0", 1)  # merging an existing line still works
    assert cart.qty_of("C0") == 2


def test_json_round_trip_and_tolerance() -> None:
    cart = Cart()
    cart.add("MOMO-CHK-STEAM", 2)
    assert Cart.from_json(cart.to_json()) == cart
    assert Cart.from_json(None).is_empty()
    assert Cart.from_json("not json").is_empty()
    assert Cart.from_json('{"a": 1}').is_empty()
    messy = '[{"code": "A", "qty": 2}, {"code": 5, "qty": 1}, {"code": "B", "qty": 0}, 7, ' \
            '{"code": "C", "qty": true}, {"code": "D", "qty": 99}]'
    assert [(ln.code, ln.qty) for ln in Cart.from_json(messy).lines] == [("A", 2), ("D", 20)]


def test_drop_unavailable(menu: Menu) -> None:
    cart = Cart()
    cart.add("MOMO-CHK-STEAM", 1)
    cart.add("GONE", 1)
    assert cart.drop_unavailable(menu) == ["GONE"]
    assert [ln.code for ln in cart.lines] == ["MOMO-CHK-STEAM"]


def test_price(menu: Menu) -> None:
    settings = Settings(_env_file=None)
    cart = Cart()
    cart.add("MOMO-CHK-STEAM", 2)   # 440
    cart.add("DRK-COKE", 1)         # 80
    cart.add("UNKNOWN", 1)          # skipped
    priced = cart.price(menu, settings)
    assert priced.subtotal == 520
    assert priced.delivery_fee == 100
    assert priced.total == 620
    assert priced.item_count == 3
    assert [p.line_total for p in priced.lines] == [440, 80]


@pytest.mark.parametrize("subtotal, fee, free_above, expected", [
    (0, 100, 2000, 0),
    (500, 100, 2000, 100),
    (1999, 100, 2000, 100),
    (2000, 100, 2000, 0),
    (5000, 100, 0, 100),   # 0 = never free
    (500, 0, 2000, 0),
])
def test_delivery_fee(subtotal: int, fee: int, free_above: int, expected: int) -> None:
    settings = Settings(_env_file=None, delivery_fee_npr=fee, free_delivery_above_npr=free_above)
    assert delivery_fee(subtotal, settings) == expected
