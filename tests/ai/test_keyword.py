"""Keyword NLU: English and romanised Nepali orders, commands and FAQ answers."""
from __future__ import annotations

import pytest

from app.ai.keyword import parse_faq
from app.contracts import ConvState, Intent, NLUContext, NLUItem
from app.core.menu import Menu

CTX = NLUContext(state=ConvState.IDLE)


def items(result):
    return {i.code: i.qty for i in result.items}


@pytest.mark.parametrize("text,expected", [
    ("2 chicken momo and 1 coke", {"MOMO-CHK-STEAM": 2, "DRK-COKE": 1}),
    ("2 chicken momo 1 coke please", {"MOMO-CHK-STEAM": 2, "DRK-COKE": 1}),
    ("dui plate jhol momo chahiyo", {"MOMO-CHK-JHOL": 2}),
    ("chicken momo 2 plate", {"MOMO-CHK-STEAM": 2}),
    ("buff c momo x3 ani ek lassi", {"MOMO-BUFF-C": 3, "DRK-LASSI": 1}),
    ("tin ota chiya", {"DRK-CHIYA": 3}),
    ("malai ek veg thakali dinus", {"THAK-VEG": 1}),
    ("chiken momo", {"MOMO-CHK-STEAM": 1}),           # typo -> fuzzy match
    ("२ chicken momo", {"MOMO-CHK-STEAM": 2}),        # Devanagari digit
    ("chicken momo, chicken momo", {"MOMO-CHK-STEAM": 2}),
    ("25 coke", {"DRK-COKE": 1}),                     # out-of-range qty ignored
])
async def test_add_items(keyword, text, expected):
    result = await keyword.understand(text, CTX)
    assert result.intent is Intent.ADD_ITEMS
    assert items(result) == expected
    assert result.source == "keyword"


async def test_quantity_capped(keyword):
    result = await keyword.understand("20 coke and 20 coke", CTX)
    assert items(result) == {"DRK-COKE": 20}


@pytest.mark.parametrize("text,intent", [
    ("namaste", Intent.GREET),
    ("hello dai", Intent.GREET),
    ("2 plate momo chahiyo", Intent.SHOW_MENU),       # which momo? show the menu
    ("is tea available?", Intent.SHOW_MENU),          # question, not an order
    ("ke ke cha khana", Intent.SHOW_MENU),
    ("mero order kaha pugyo", Intent.ORDER_STATUS),
    ("where is my order?", Intent.ORDER_STATUS),
    ("talk to staff please", Intent.HANDOFF),
    ("I want to cancel", Intent.CANCEL),
    ("cancel my order", Intent.CANCEL),
    ("show my cart", Intent.VIEW_CART),
    ("place order now", Intent.CHECKOUT),
    ("asdf qwer", Intent.UNKNOWN),
    ("", Intent.UNKNOWN),
])
async def test_intents(keyword, text, intent):
    assert (await keyword.understand(text, CTX)).intent is intent


@pytest.mark.parametrize("text,fragment", [
    ("delivery kati time lagcha?", "30 to 45 minutes"),
    ("do you deliver to lalitpur", "Ring Road"),
    ("what is your opening hours", "10:00 AM"),
    ("how do I cancel my order?", "type *staff*"),
    ("veg food cha?", "veg momo"),
    ("can I pay with esewa", "eSewa"),
])
async def test_faq(keyword, text, fragment):
    result = await keyword.understand(text, CTX)
    assert result.intent is Intent.FAQ
    assert fragment in result.answer


def test_parse_faq_sections(faq_text):
    sections = parse_faq(faq_text)
    assert len(sections) >= 10
    hours = next(s for s in sections if s.title == "Opening hours")
    assert "open" in hours.keywords and "kati baje" in hours.keywords
    assert hours.answer.startswith("We take orders")
    assert parse_faq("") == []
    assert parse_faq("## Only title\nAnswer here")[0].keywords == ("only title",)


async def test_reload_menu_and_unavailable_items(keyword):
    menu = Menu.from_dict({"categories": [{"id": "drinks", "title": "Drinks", "items": [
        {"code": "DRK-COKE", "name": "Coke", "price": 80, "available": False},
        {"code": "DRK-JUICE", "name": "Mango Juice", "price": 150, "aliases": ["juice"]}]}]})
    keyword.reload_menu(menu)
    assert (await keyword.understand("2 juice", CTX)).items == (NLUItem("DRK-JUICE", 2),)
    assert (await keyword.understand("2 coke", CTX)).intent is not Intent.ADD_ITEMS


@pytest.mark.parametrize("text", [
    "cancel chicken momo", "chiya chahiyena", "remove the coke", "coke chaidaina",
])
async def test_negated_items_are_not_added(keyword, text):
    result = await keyword.understand(text, CTX)
    assert result.intent is Intent.VIEW_CART      # show the cart so they can edit it
    assert result.items == ()


async def test_place_my_order_is_checkout(keyword):
    assert (await keyword.understand("place my order", CTX)).intent is Intent.CHECKOUT


@pytest.mark.parametrize("text,expected", [
    ("2 pani", {"DRK-WATER": 2}),
    ("pani", {"DRK-WATER": 1}),
    ("chicken momo ra pani", {"MOMO-CHK-STEAM": 1, "DRK-WATER": 1}),
    ("chicken momo pani 2 coke", {"MOMO-CHK-STEAM": 1, "DRK-COKE": 2}),  # pani = also
])
async def test_pani_is_water_unless_it_means_also(keyword, text, expected):
    result = await keyword.understand(text, CTX)
    assert result.intent is Intent.ADD_ITEMS
    assert items(result) == expected


async def test_postfix_quantities_split_by_commas(keyword):
    result = await keyword.understand("chicken momo 2, coke 3", CTX)
    assert items(result) == {"MOMO-CHK-STEAM": 2, "DRK-COKE": 3}
