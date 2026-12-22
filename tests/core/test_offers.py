"""Offers (data/offers.yaml): loading, the three rule types, no stacking, server pricing."""
from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.core.menu import Menu
from app.core.offers import (
    Offer,
    apply_offers,
    load_offers,
    offer_badges,
    parse_offer,
)
from app.core.store import quote
from tests.conftest import MENU_FILE

REPO_OFFERS = Path(__file__).resolve().parents[2] / "data" / "offers.yaml"
TODAY = date(2026, 12, 22)
NOON = datetime(2026, 12, 22, 6, 15, tzinfo=UTC)      # 12:00 in Kathmandu


@pytest.fixture(scope="module")
def menu() -> Menu:
    return Menu.load(MENU_FILE)


def pct(**kw) -> Offer:
    return Offer(id="p", title="10% off momo", description="", kind="percent_off",
                 category="momo", percent=10, **kw)


B2G1 = Offer(id="b", title="Veg momo 3 for 2", description="", kind="buy_x_get_y",
             item="MOMO-VEG-STEAM", buy=2, get=1)
FREE = Offer(id="f", title="Free delivery over Rs 1,200", description="",
             kind="free_delivery_over", amount=1200)


def test_sample_offers_file_is_valid(menu) -> None:
    offers, problems = load_offers(REPO_OFFERS, menu)
    assert problems == []
    assert {o.kind for o in offers} == {"percent_off", "buy_x_get_y", "free_delivery_over"}


def test_missing_file_means_no_offers(tmp_path) -> None:
    assert load_offers(tmp_path / "none.yaml") == ([], [])


def test_bad_entries_are_skipped_with_reasons(tmp_path, menu) -> None:
    f = tmp_path / "offers.yaml"
    f.write_text("""offers:
  - {id: ok, title: Fine offer, type: free_delivery_over, amount: 900}
  - {id: ok, title: Same id, type: free_delivery_over, amount: 900}
  - {id: BAD ID, title: x, type: percent_off}
  - {id: nocat, title: No such category, type: percent_off, category: pizza, percent: 10}
  - {id: noitem, title: No such item, type: buy_x_get_y, item: NOPE, buy: 1, get: 1}
  - {id: toomuch, title: Too much, type: percent_off, category: momo, percent: 95}
  - {id: kind, title: Unknown kind, type: cashback}
  - {id: when, title: Bad date, type: free_delivery_over, amount: 5, ends: soon}
""", encoding="utf-8")
    offers, problems = load_offers(f, menu)
    assert [o.id for o in offers] == ["ok"]
    assert len(problems) == 7
    assert any("pizza" in p for p in problems) and any("NOPE" in p for p in problems)


def test_broken_yaml_does_not_raise(tmp_path) -> None:
    f = tmp_path / "offers.yaml"
    f.write_text("offers: [\n", encoding="utf-8")
    offers, problems = load_offers(f)
    assert offers == [] and problems


def test_percent_off_category(menu) -> None:
    momo = menu.get_item("MOMO-CHK-STEAM")
    chow = menu.get_item("CHOW-CHK")
    applied, after = apply_offers([pct()], [(momo, 2), (chow, 1)], TODAY, menu)
    assert [d.amount for d in applied.discounts] == [44]
    assert applied.discounts[0].label == "10% off Momo"
    assert after == 220 * 2 + 200 - 44


def test_buy_x_get_y(menu) -> None:
    veg = menu.get_item("MOMO-VEG-STEAM")
    for qty, free in [(1, 0), (2, 0), (3, 1), (5, 1), (6, 2)]:
        applied, _ = apply_offers([B2G1], [(veg, qty)], TODAY, menu)
        assert applied.total == free * veg.price, qty


def test_line_gets_only_the_best_offer(menu) -> None:
    veg = menu.get_item("MOMO-VEG-STEAM")          # covered by both offers
    applied, _ = apply_offers([pct(), B2G1], [(veg, 3)], TODAY, menu)
    assert len(applied.discounts) == 1
    assert applied.discounts[0].offer_id == "b" and applied.total == 170
    applied, _ = apply_offers([pct(), B2G1], [(veg, 2)], TODAY, menu)
    assert applied.discounts[0].offer_id == "p" and applied.total == 34


def test_free_delivery_uses_total_after_discounts(menu) -> None:
    thak = menu.get_item("THAK-MUT")                # 650
    applied, after = apply_offers([FREE], [(thak, 2)], TODAY, menu)
    assert applied.free_delivery is FREE and after == 1300
    applied, _ = apply_offers([FREE, pct()], [(menu.get_item("MOMO-CHK-C"), 4)], TODAY, menu)
    assert applied.free_delivery is None            # 1120 - 112 < 1200


def test_dates_and_pause(menu) -> None:
    momo = menu.get_item("MOMO-CHK-STEAM")
    for offer in (pct(active=False), pct(ends=date(2026, 12, 21)),
                  pct(starts=date(2026, 12, 23))):
        assert apply_offers([offer], [(momo, 1)], TODAY, menu)[0].total == 0
    assert apply_offers([pct(ends=TODAY)], [(momo, 1)], TODAY, menu)[0].total == 22


def test_badges(menu) -> None:
    assert offer_badges([pct()], menu.get_item("MOMO-CHK-STEAM"), TODAY) == "10% off"
    assert offer_badges([B2G1], menu.get_item("MOMO-VEG-STEAM"), TODAY) == "Buy 2 get 1"
    assert offer_badges([pct()], menu.get_item("CHOW-CHK"), TODAY) == ""


def test_parse_offer_dates_from_yaml_dates() -> None:
    o = parse_offer({"id": "x1", "title": "Dated", "type": "free_delivery_over",
                     "amount": 500, "starts": date(2026, 1, 1), "ends": "2026-12-31"})
    assert o.starts == date(2026, 1, 1) and o.ends == date(2026, 12, 31)


def test_quote_shows_discount_lines_and_free_delivery(settings, menu) -> None:
    q = quote(menu, settings, {"MOMO-CHK-STEAM": 2}, NOON, [pct(), FREE])
    assert q.subtotal == 440 and q.discount == 44
    assert q.delivery_fee == settings.delivery_fee_npr
    assert q.total == 440 - 44 + settings.delivery_fee_npr
    assert q.to_free_delivery == 1200 - 396
    body = q.as_json()
    assert body["discount"] == 44 and body["offers"][0]["label"] == "10% off Momo"
    q = quote(menu, settings, {"THAK-MUT": 2}, NOON, [FREE])
    assert q.delivery_fee == 0 and q.total == 1300 and q.to_free_delivery == 0
    assert q.as_json()["free_delivery_offer"] == "Free delivery over Rs 1,200"
    assert q.offers.note == "Free delivery over Rs 1,200"


def test_quote_without_offers_is_unchanged(settings, menu) -> None:
    q = quote(menu, settings, {"MOMO-CHK-STEAM": 2}, NOON)
    assert q.discount == 0 and q.total == 440 + settings.delivery_fee_npr
