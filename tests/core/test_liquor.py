"""Liquor: menu schema, selling rules, the chat's 18+ question and the ID flag on orders."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text

from app.contracts import Channel, ConvState, PaymentMethod
from app.core.cart import Cart
from app.core.liquor import RIDER_NOTE, bad_dry_days, liquor_state
from app.core.menu import Menu, MenuError
from app.db.base import SCHEMA_VERSION, init_db
from app.kitchen.excel import ORDERS_HEADERS, ExcelLog
from app.kitchen.ticket import render_ticket, ticket_to_text
from tests.conftest import MENU_FILE
from tests.core.conftest import Chat

# 2026-12-19 06:00 UTC = 11:45 Kathmandu; 17:00 UTC = 22:45 Kathmandu
NOON = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)
LATE = datetime(2026, 12, 19, 17, 0, tzinfo=UTC)


def _menu(**item) -> dict:
    base = {"code": "BEER-X", "name": "Beer X", "price": 400}
    base.update(item)
    return {"categories": [{"id": "beer", "title": "Beer", "section": "liquor",
                            "items": [base]}]}


# ---------------------------------------------------------------- schema

def test_sample_menu_has_food_and_liquor_sections() -> None:
    menu = Menu.load(MENU_FILE)
    sections = {c.section for c in menu.categories}
    assert sections == {"food", "liquor"}
    beer = menu.get_item("BEER-GORKHA-650")
    assert beer is not None and beer.is_liquor and beer.size == "650 ml" and beer.abv == 5.0
    assert menu.get_item("MOMO-CHK-STEAM").popular and not menu.get_item("MOMO-CHK-STEAM").is_liquor
    assert "SAMPLE DATA" in MENU_FILE.read_text(encoding="utf-8")   # owner must replace prices


def test_item_extras_parse() -> None:
    menu = Menu.from_dict(_menu(image="beer/x.webp", size="330 ml", abv=4.5,
                                tags=["lager", "can"], popular=True))
    item = menu.get_item("BEER-X")
    assert (item.image, item.size, item.abv, item.tags, item.popular, item.section) == \
        ("beer/x.webp", "330 ml", 4.5, ("lager", "can"), True, "liquor")


@pytest.mark.parametrize(("extra", "message"), [
    ({"image": "../secret.png"}, "image"),
    ({"image": "Beer.PNG"}, "image"),
    ({"image": "beer/x.gif"}, "image"),
    ({"size": "x" * 17}, "size"),
    ({"abv": 140}, "abv"),
    ({"abv": True}, "abv"),
    ({"tags": "lager"}, "tags"),
    ({"tags": ["a", "b", "c", "d", "e", "f"]}, "tags"),
    ({"popular": "yes"}, "popular"),
    ({"section": "food"}, "section"),
])
def test_bad_item_extras_are_refused(extra, message) -> None:
    with pytest.raises(MenuError, match=message):
        Menu.from_dict(_menu(**extra))


def test_bad_category_section_is_refused() -> None:
    data = _menu()
    data["categories"][0]["section"] = "drinks"
    with pytest.raises(MenuError, match="section"):
        Menu.from_dict(data)


def test_find_matches_every_word() -> None:
    menu = Menu.load(MENU_FILE)
    assert {i.code for i in menu.find("veg momo")} >= {"MOMO-VEG-STEAM", "MOMO-VEG-FRY"}
    assert all("MOMO" in i.code for i in menu.find("momo"))
    assert {i.code for i in menu.find("khukri")} == {"RUM-KHUKRI-750", "RUM-KHUKRI-375"}
    assert menu.find("   ") == []


# ---------------------------------------------------------------- rules

def test_state_ok_within_hours(settings) -> None:
    s = settings.model_copy(update={"liquor_enabled": True, "liquor_hours": "11:00-22:00"})
    state = liquor_state(NOON, s)
    assert state.sellable and state.note == "" and state.hours == "11:00 AM - 10:00 PM"


def test_state_outside_hours(settings) -> None:
    s = settings.model_copy(update={"liquor_enabled": True, "liquor_hours": "11:00-22:00"})
    state = liquor_state(LATE, s)
    assert state.reason == "hours" and not state.sellable and state.enabled
    assert state.note == "Liquor is sold 11:00 AM - 10:00 PM only."


def test_state_disabled(settings) -> None:
    state = liquor_state(NOON, settings.model_copy(update={"liquor_enabled": False}))
    assert state.reason == "disabled" and not state.enabled


def test_state_dry_day_uses_kathmandu_date(settings) -> None:
    s = settings.model_copy(update={"liquor_enabled": True,
                                    "liquor_dry_days": "2026-12-19, 2027-01-01"})
    assert liquor_state(NOON, s).reason == "dry_day"
    # 2026-12-18 18:30 UTC is already 00:15 on the 19th in Kathmandu
    assert liquor_state(datetime(2026, 12, 18, 18, 30, tzinfo=UTC), s).reason == "dry_day"
    assert liquor_state(datetime(2026, 12, 18, 18, 0, tzinfo=UTC), s).reason == "ok"


def test_bad_dry_days_are_reported_not_fatal(settings) -> None:
    s = settings.model_copy(update={"liquor_enabled": True,
                                    "liquor_dry_days": "2026-12-19,tihar,2026-13-01"})
    assert bad_dry_days(s) == ["tihar", "2026-13-01"]
    assert liquor_state(NOON, s).reason == "dry_day"


# ---------------------------------------------------------------- chat

@pytest.fixture
def lchat(core) -> Chat:
    return Chat(core(liquor_enabled=True, liquor_hours="11:00-22:00"))


async def test_chat_hides_liquor_when_disabled(chat: Chat) -> None:
    await chat.tap("MENU")
    assert "CAT:beer" not in chat.option_ids
    await chat.tap("CAT:beer")
    assert chat.state is ConvState.BROWSE_CATEGORIES or "ITEM:BEER-GORKHA-650" not in \
        chat.option_ids


async def test_chat_asks_age_once_then_opens_category(lchat: Chat) -> None:
    await lchat.tap("MENU")
    assert "CAT:beer" in lchat.option_ids
    await lchat.tap("CAT:beer")
    assert lchat.option_ids == ["AGE:yes", "AGE:no"]
    assert "18 or older" in lchat.text_out
    await lchat.tap("AGE:yes")
    assert lchat.state is ConvState.BROWSE_ITEMS and "ITEM:BEER-GORKHA-650" in lchat.option_ids
    await lchat.tap("ITEM:BEER-GORKHA-650")
    await lchat.tap("QTY:2")
    assert lchat.cart.qty_of("BEER-GORKHA-650") == 2
    await lchat.tap("CAT:spirits")                      # no second question
    assert "ITEM:RUM-KHUKRI-750" in lchat.option_ids


async def test_chat_age_no_removes_bottles(lchat: Chat) -> None:
    await lchat.tap("ITEM:BEER-TUBORG-650")
    assert lchat.option_ids == ["AGE:yes", "AGE:no"]
    await lchat.tap("AGE:no")
    assert lchat.state is ConvState.BROWSE_CATEGORIES and lchat.cart.is_empty()
    assert "food menu" in lchat.text_out


async def test_chat_outside_hours_hides_and_refuses(lchat: Chat) -> None:
    await lchat.tap("CAT:beer")
    await lchat.tap("AGE:yes")
    await lchat.tap("ITEM:BEER-GORKHA-650")
    await lchat.tap("QTY:1")
    await lchat.tap("ITEM:MOMO-CHK-STEAM")
    await lchat.tap("QTY:2")
    lchat.c.engine.clock.now = LATE.replace(hour=16)    # 21:45 KTM: still open for food
    lchat.c.engine.settings.liquor_hours = "11:00-21:00"
    await lchat.tap("MENU")
    assert "CAT:beer" not in lchat.option_ids
    await lchat.tap("CART:view")
    assert lchat.cart.qty_of("BEER-GORKHA-650") == 0 and lchat.cart.qty_of("MOMO-CHK-STEAM") == 2
    assert "Gorkha Beer" in lchat.text_out


async def test_chat_checkout_asks_age_for_typed_bottles(core) -> None:
    from app.contracts import Intent, NLUItem, NLUResult
    from app.core.stubs import StaticNLU

    nlu = StaticNLU({"2 gorkha": NLUResult(intent=Intent.ADD_ITEMS,
                                           items=(NLUItem("BEER-GORKHA-650", 2),))})
    c = core(liquor_enabled=True, nlu=nlu)
    chat = Chat(c)
    await chat.text("2 gorkha")
    assert chat.cart.qty_of("BEER-GORKHA-650") == 2
    await chat.tap("CART:checkout")
    assert chat.option_ids == ["AGE:yes", "AGE:no"]
    await chat.tap("AGE:yes")
    assert chat.state is ConvState.ASK_NAME


async def test_chat_order_with_liquor_is_flagged(lchat: Chat) -> None:
    await lchat.tap("CAT:beer")
    await lchat.tap("AGE:yes")
    await lchat.tap("ITEM:BEER-GORKHA-650")
    await lchat.tap("QTY:1")
    await lchat.tap("CART:checkout")
    await lchat.text("Sita Sharma")
    await lchat.tap("PHONE:use_wa")
    await lchat.text("Baneshwor, near Everest Bank")
    await lchat.tap("PAY:cod")
    await lchat.tap("CONFIRM:yes")
    order = lchat.c.orders.latest_for_user(Channel.WHATSAPP, lchat.user_id)
    assert order is not None and order.age_check


async def test_food_only_order_is_not_flagged(container) -> None:
    cart = Cart()
    cart.add("MOMO-CHK-STEAM", 2)
    order = container.orders.create_order(
        channel=Channel.WHATSAPP, user_id="9779800000001", cart=cart, name="Sita",
        phone="9800000001", address="Baneshwor, near Everest Bank", note=None,
        method=PaymentMethod.COD)
    assert order.age_check is False


# ---------------------------------------------------------------- kitchen output

def _liquor_order(container):
    cart = Cart()
    cart.add("MOMO-CHK-STEAM", 1)
    cart.add("BEER-GORKHA-650", 2)
    return container.orders.create_order(
        channel=Channel.WEB, user_id="9800000001", cart=cart, name="Sita Sharma",
        phone="9800000001", address="Baneshwor, near Everest Bank", note=None,
        method=PaymentMethod.COD, source_message_id="store.t1")


def test_ticket_says_check_id_and_web(container) -> None:
    order = _liquor_order(container)
    out = ticket_to_text(render_ticket(order, kitchen_name="K", columns=32, tz="Asia/Kathmandu"))
    assert RIDER_NOTE in out and "via Web" in out
    assert all(len(line) <= 32 for line in out.splitlines())
    assert out.isascii()


def test_excel_has_age_check_and_web_channel(container, tmp_path) -> None:
    order = _liquor_order(container)
    log = ExcelLog(tmp_path, "Asia/Kathmandu")
    from openpyxl import load_workbook
    path = log.append(order)
    ws = load_workbook(path)["Orders"]
    header = [c.value for c in ws[1]]
    row = [c.value for c in ws[2]]
    age = header.index("Age Check")
    assert header == ORDERS_HEADERS
    assert row[3] == "web" and row[age] == RIDER_NOTE


def test_excel_names_new_column_in_an_old_file(container, tmp_path) -> None:
    from openpyxl import Workbook, load_workbook
    log = ExcelLog(tmp_path, "Asia/Kathmandu")
    order = _liquor_order(container)
    old = Workbook()
    old.active.title = "Orders"
    old.active.append(ORDERS_HEADERS[:ORDERS_HEADERS.index("Age Check")])
    old.create_sheet("Items").append(["Order Ref"])
    old.save(log.path_for(order.created_at))
    ws = load_workbook(log.append(order))["Orders"]
    assert [c.value for c in ws[1]] == ORDERS_HEADERS


def test_old_database_gets_the_new_column(tmp_path) -> None:
    url = f"sqlite:///{tmp_path}/old.db"
    eng = create_engine(url)
    with eng.begin() as conn:   # the v1 orders table, without age_check
        conn.exec_driver_sql("CREATE TABLE orders (id INTEGER PRIMARY KEY, order_ref VARCHAR(24))")
    from app.db.base import make_engine
    new = make_engine(url)
    init_db(new)
    with new.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(orders)"))}
        version = conn.execute(text("SELECT version FROM schema_version")).scalar()
    assert {"age_check", "discount", "offer_note", "deliver_at"} <= cols
    assert version == SCHEMA_VERSION
    init_db(new)   # idempotent
