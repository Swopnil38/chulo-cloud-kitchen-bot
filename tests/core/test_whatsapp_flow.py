"""Conversation polish: 0 = back, returning customers, help, free delivery, staff handoff."""
from __future__ import annotations

from collections.abc import Callable

from app.container import Container
from app.contracts import ConvState
from app.db import repo
from tests.core.conftest import Chat, FixedClock


async def _fill(chat: Chat, code: str = "MOMO-CHK-STEAM", qty: int = 2) -> None:
    await chat.tap(f"ITEM:{code}")
    await chat.text(str(qty))


async def _order_once(chat: Chat) -> None:
    await _fill(chat)
    await chat.tap("CART:checkout")
    await chat.text("Sita Sharma")
    await chat.tap("PHONE:use_wa")
    await chat.text("Baneshwor, near Everest Bank")
    await chat.tap("PAY:cod")
    await chat.tap("CONFIRM:yes")
    assert chat.state is ConvState.ORDER_PLACED


async def test_zero_goes_back_from_items_and_to_menu_elsewhere(chat: Chat) -> None:
    await chat.tap("CAT:momo")
    await chat.text("0")
    assert chat.state is ConvState.BROWSE_CATEGORIES
    await chat.text("hi")
    await chat.text("0")
    assert chat.state is ConvState.BROWSE_CATEGORIES


async def test_zero_is_still_a_quantity(chat: Chat) -> None:
    await _fill(chat)
    await chat.tap("CART:edit")
    await chat.tap("LINE:MOMO-CHK-STEAM")
    await chat.text("0")
    assert chat.cart.is_empty()


async def test_returning_customer_new_address_keeps_name_and_phone(chat: Chat) -> None:
    await _order_once(chat)
    await _fill(chat, "DRK-LASSI", 3)
    await chat.tap("CART:checkout")
    await chat.text("2")                           # New address
    assert chat.state is ConvState.ASK_ADDRESS
    await chat.text("Jhamsikhel, near the school")
    assert chat.state is ConvState.CHOOSE_PAYMENT
    ctx = chat.ctx
    assert ctx["draft_name"] == "Sita Sharma" and ctx["draft_phone"] == "9800000001"
    assert ctx["draft_address"] == "Jhamsikhel, near the school"


async def test_change_payment_from_review(chat: Chat) -> None:
    await _fill(chat)
    await chat.tap("CART:checkout")
    await chat.text("Sita Sharma")
    await chat.tap("PHONE:use_wa")
    await chat.text("Baneshwor, near Everest Bank")
    await chat.tap("PAY:cod")
    assert "CONFIRM:payment" in chat.option_ids
    await chat.tap("CONFIRM:payment")
    assert chat.state is ConvState.CHOOSE_PAYMENT


async def test_free_delivery_progress(chat: Chat) -> None:
    await _fill(chat)
    assert "Add Rs 1,560 more for free delivery." in chat.text_out
    await _fill(chat, "THAK-MUT", 3)
    assert "free delivery" not in chat.text_out.replace("Delivery: Free", "")
    assert "Delivery: Free" in chat.text_out


async def test_help_when_idle_offers_options(chat: Chat) -> None:
    await chat.text("help")
    assert "*How to order*" in chat.text_out and "Namaste" not in chat.text_out
    assert chat.option_ids[0] == "MENU" and "HANDOFF" in chat.option_ids


async def test_unknown_reply_to_options_apologises(chat: Chat) -> None:
    await chat.text("hi")
    await chat.text("qwerty asdf")
    assert chat.text_out.startswith("Sorry, I didn't get that.")
    assert chat.option_ids[0] == "MENU"


async def test_closed_greeting_and_checkout(core: Callable[..., Container],
                                            clock: FixedClock) -> None:
    c = core(open_hours="18:00-21:30")             # 11:45 in Kathmandu: closed
    chat = Chat(c)
    await chat.text("hi")
    assert "closed right now" in chat.text_out and "6:00 PM - 9:30 PM" in chat.text_out
    await _fill(chat)
    await chat.tap("CART:checkout")
    assert "closed right now" in chat.text_out


async def test_handoff_pauses_flags_board_and_resumes(container: Container, chat: Chat,
                                                      clock: FixedClock) -> None:
    await _fill(chat)
    await chat.text("talk to staff")
    assert "told our staff" in chat.text_out and "30 minutes" in chat.text_out
    assert "call 9800000000" in chat.text_out
    assert await chat.text("hello?") == []           # bot stays quiet
    with container.session_factory() as db:
        [h] = repo.active_handoffs(db, clock.now)
    assert h.user_id == chat.user_id and h.since == clock.now
    # staff turn the bot back on from the board
    with container.session_factory() as db, db.begin():
        assert repo.end_handoff(db, h.session_id) is True
    with container.session_factory() as db, db.begin():
        assert repo.end_handoff(db, h.session_id) is False
        assert repo.active_handoffs(db, clock.now) == []
    assert await chat.text("cart") != []
    assert not chat.cart.is_empty()                  # the cart survived the handoff


async def test_handoff_runs_out(container: Container, chat: Chat, clock: FixedClock) -> None:
    await chat.text("staff")
    clock.advance(minutes=31)
    with container.session_factory() as db:
        assert repo.active_handoffs(db, clock.now) == []
    assert await chat.text("hi") != []


async def test_handoff_when_closed(core: Callable[..., Container]) -> None:
    chat = Chat(core(open_hours="18:00-21:30"))
    await chat.text("staff")
    assert "closed right now" in chat.text_out and "6:00 PM" in chat.text_out


async def test_menu_ends_handoff(chat: Chat, container: Container, clock: FixedClock) -> None:
    await chat.text("staff")
    await chat.text("menu")
    assert chat.state is ConvState.BROWSE_CATEGORIES
    with container.session_factory() as db:
        assert repo.active_handoffs(db, clock.now) == []
