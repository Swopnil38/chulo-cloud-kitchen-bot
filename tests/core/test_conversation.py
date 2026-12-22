"""Conversation engine flow tests (state machine, shortcuts, payments, edge cases)."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
import yaml

from app.contracts import (
    Channel,
    ConvState,
    IncomingMessage,
    Intent,
    NLUItem,
    NLUResult,
    Option,
    OrderStatus,
    OrderView,
    OutgoingMessage,
    PaymentMethod,
    PaymentStart,
    PaymentStatus,
    UrlButton,
)
from app.core.conversation import check_messages
from app.core.menu import Menu
from app.core.stubs import StaticNLU
from app.db import repo
from tests.conftest import MENU_FILE

from .conftest import Chat


class FakePayments:
    """PaymentService with COD, eSewa and Fonepay behaving like the real providers."""

    def __init__(self, orders, methods=(PaymentMethod.COD, PaymentMethod.ESEWA,
                                         PaymentMethod.FONEPAY)) -> None:
        self.orders = orders
        self.methods = list(methods)
        self.started: list[tuple[int, PaymentMethod]] = []
        self.fail_for: set[PaymentMethod] = set()

    def available_methods(self) -> list[PaymentMethod]:
        return self.methods

    async def start(self, order: OrderView) -> PaymentStart:
        self.started.append((order.id, order.payment_method))
        if order.payment_method in self.fail_for:
            raise RuntimeError("provider down")
        if order.payment_method is PaymentMethod.COD:
            view = await self.orders.confirm_cod(order.id)
            return PaymentStart([OutgoingMessage(text=f"COD {view.order_ref}")], True)
        self.orders.set_payment_pending(order.id)
        if order.payment_method is PaymentMethod.FONEPAY:
            return PaymentStart([OutgoingMessage(
                text=f"Scan QR, pay Rs {order.total}, remark {order.order_ref}",
                image_path="/pay/fonepay/qr.png", style="buttons",
                options=[Option("PAID:fonepay", "I have paid"),
                         Option("PAY:change", "Other method")])], False)
        return PaymentStart([OutgoingMessage(
            text=f"Pay Rs {order.total} with eSewa. Type *change* to pick another method.",
            url_button=UrlButton("Pay with eSewa", f"https://x.test/pay/{order.order_ref}"))],
            False)

    async def reconcile(self) -> None:
        return None


@pytest.fixture
def pay_container(core):
    return core(payments_factory=lambda orders: FakePayments(orders))


@pytest.fixture
def pchat(pay_container) -> Chat:
    return Chat(pay_container)


def _orders(c, user="9779800000001", channel=Channel.WHATSAPP) -> list[OrderView]:
    from sqlalchemy import select

    from app.db.models import Order

    with c.session_factory() as db:
        rows = db.scalars(select(Order).where(Order.channel_user_id == user,
                                              Order.channel == str(channel))
                          .order_by(Order.id)).all()
        return [o.to_view() for o in rows]


async def _fill_cart(chat: Chat, code: str = "MOMO-CHK-STEAM", qty: int = 2) -> None:
    await chat.tap(f"ITEM:{code}")
    await chat.tap(f"QTY:{qty}")


async def _to_payment(chat: Chat) -> None:
    """Cart -> details for a first-time WhatsApp customer, ends in CHOOSE_PAYMENT."""
    await chat.tap("CART:checkout")
    await chat.text("Sita Sharma")
    await chat.tap("PHONE:use_wa")
    await chat.text("Baneshwor, near Everest Bank")
    assert chat.state is ConvState.CHOOSE_PAYMENT


# ======================================================================== happy paths


async def test_full_cod_order_by_payloads(chat: Chat, container, sink) -> None:
    sent = 0
    for step in [("text", "hi"), ("tap", "MENU"), ("tap", "CAT:momo"),
                 ("tap", "ITEM:MOMO-CHK-STEAM"), ("tap", "QTY:2"), ("tap", "CART:checkout"),
                 ("text", "Sita Sharma"), ("tap", "PHONE:use_wa"),
                 ("text", "Baneshwor, near Everest Bank"), ("tap", "PAY:cod"),
                 ("tap", "CONFIRM:yes")]:
        replies = await (chat.text(step[1]) if step[0] == "text" else chat.tap(step[1]))
        assert 1 <= len(replies) <= 2
        sent += len(replies)
    assert chat.state is ConvState.ORDER_PLACED
    assert "Order confirmed" in chat.text_out
    assert "please keep *Rs 540* ready" in chat.text_out
    [order] = _orders(container)
    assert order.status is OrderStatus.CONFIRMED
    assert order.payment_status is PaymentStatus.COD_DUE
    assert order.phone == "9800000001" and order.customer_name == "Sita Sharma"
    assert len(sink.confirmed) == 1
    assert chat.cart.is_empty() and "pending_order_id" not in chat.ctx
    assert sent == 11
    # next message after ORDER_PLACED starts over from IDLE
    await chat.text("hello")
    assert chat.state is ConvState.IDLE
    assert "STATUS" in chat.option_ids


async def test_full_order_by_typed_numbers_on_messenger(container) -> None:
    chat = Chat(container, channel=Channel.MESSENGER, user_id="psid-1")
    await chat.text("namaste")
    assert chat.option_ids == ["MENU", "HANDOFF"]
    await chat.text("1")                       # View Menu
    assert chat.state is ConvState.BROWSE_CATEGORIES
    await chat.text("1")                       # Momo
    assert chat.state is ConvState.BROWSE_ITEMS
    await chat.text("2")                       # Buff Steam Momo
    assert chat.ctx["qty_item"] == "MOMO-BUFF-STEAM"
    await chat.text("dui")                     # quantity in romanised Nepali
    assert chat.cart.qty_of("MOMO-BUFF-STEAM") == 2
    await chat.text("1")                       # Checkout
    assert chat.state is ConvState.ASK_NAME
    await chat.text("ram thapa")
    assert chat.state is ConvState.ASK_PHONE
    assert chat.option_ids == []               # no WhatsApp number on Messenger
    await chat.text("+977 980-0000002")
    assert chat.state is ConvState.ASK_ADDRESS
    await chat.text("Jhamsikhel, opposite the school")
    await chat.text("1")                       # Cash on Delivery
    assert chat.state is ConvState.CONFIRM_ORDER
    await chat.text("yes")
    assert chat.state is ConvState.ORDER_PLACED
    [order] = _orders(container, "psid-1", Channel.MESSENGER)
    assert order.customer_name == "Ram Thapa" and order.phone == "9800000002"


async def test_nlu_add_items_shortcut(core) -> None:
    nlu = StaticNLU(scripted={"2 chicken momo and 1 coke": NLUResult(
        intent=Intent.ADD_ITEMS,
        items=(NLUItem("MOMO-CHK-STEAM", 2), NLUItem("DRK-COKE", 1), NLUItem("FAKE", 3)),
        source="llm")})
    chat = Chat(core(nlu=nlu))
    replies = await chat.text("2 chicken momo and 1 coke")
    assert chat.state is ConvState.CART_REVIEW
    assert replies[0].text.startswith("✅ Added 2 × Chicken Steam Momo, 1 × Coke 500ml.")
    assert "Rs 620" in replies[0].text
    assert chat.option_ids == ["CART:checkout", "CART:add_more", "CART:edit", "CART:clear"]
    assert [(ln.code, ln.qty) for ln in chat.cart.lines] == [("MOMO-CHK-STEAM", 2),
                                                             ("DRK-COKE", 1)]


async def test_saved_details_shortcut(chat: Chat) -> None:
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:cod")
    await chat.tap("CONFIRM:yes")
    await _fill_cart(chat, "DRK-LASSI", 3)
    await chat.tap("CART:checkout")
    assert chat.state is ConvState.CONFIRM_DETAILS
    assert "Deliver to *Baneshwor" in chat.text_out
    assert "Sita Sharma · 9800000001" in chat.text_out
    assert chat.option_ids == ["DETAILS:use_saved", "DETAILS:new_address", "DETAILS:change"]
    await chat.tap("DETAILS:use_saved")
    assert chat.state is ConvState.CHOOSE_PAYMENT
    await chat.tap("PAY:cod")
    assert "Sita Sharma" in chat.text_out
    await chat.tap("CONFIRM:yes")
    assert chat.state is ConvState.ORDER_PLACED


async def test_saved_details_change(chat: Chat) -> None:
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:cod")
    await chat.tap("CONFIRM:yes")
    await _fill_cart(chat)
    await chat.tap("CART:checkout")
    await chat.text("change")
    assert chat.state is ConvState.ASK_NAME


async def test_order_note_saved(chat: Chat, container) -> None:
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:cod")
    await chat.text("less spicy please")
    assert chat.state is ConvState.CONFIRM_ORDER
    assert "Note: less spicy please" in chat.text_out
    await chat.tap("CONFIRM:yes")
    assert _orders(container)[0].note == "less spicy please"


# ======================================================================== business rules


async def test_minimum_order(chat: Chat) -> None:
    await _fill_cart(chat, "DRK-COKE", 1)
    await chat.tap("CART:checkout")
    assert "Minimum order is Rs 300" in chat.text_out
    assert "Rs 220 more" in chat.text_out
    assert chat.option_ids[0] == "CART:add_more"
    assert chat.state is ConvState.CART_REVIEW


async def test_closed_hours_refuses_checkout_but_shows_menu(core, clock) -> None:
    chat = Chat(core(open_hours="10:00-21:30"))
    clock.now = datetime(2026, 12, 19, 16, 30, tzinfo=UTC)   # 22:15 in Kathmandu
    await chat.tap("MENU")
    assert chat.state is ConvState.BROWSE_CATEGORIES
    await _fill_cart(chat)
    await chat.tap("CART:checkout")
    assert "closed" in chat.text_out and "10:00 AM - 9:30 PM" in chat.text_out
    assert chat.state is ConvState.CART_REVIEW


async def test_unavailable_item_dropped_at_checkout(chat: Chat, container, tmp_path) -> None:
    await _fill_cart(chat, "MOMO-CHK-STEAM", 2)
    await _fill_cart(chat, "THAK-VEG", 1)
    data = yaml.safe_load(MENU_FILE.read_text())
    for cat in data["categories"]:
        for item in cat["items"]:
            if item["code"] == "THAK-VEG":
                item["available"] = False
    path = tmp_path / "menu.yaml"
    path.write_text(yaml.safe_dump(data))
    container.reload_menu(Menu.load(path))
    await chat.tap("CART:checkout")
    assert "Veg Thakali Set is no longer available" in chat.text_out
    assert chat.state is ConvState.CART_REVIEW
    assert [ln.code for ln in chat.cart.lines] == ["MOMO-CHK-STEAM"]


# ======================================================================== cart editing


async def test_cart_edit_line_set_and_remove(chat: Chat) -> None:
    await _fill_cart(chat, "MOMO-CHK-STEAM", 2)
    await _fill_cart(chat, "DRK-LASSI", 3)
    await chat.tap("CART:edit")
    assert chat.state is ConvState.EDIT_CART
    assert chat.option_ids == ["LINE:MOMO-CHK-STEAM", "LINE:DRK-LASSI", "NAV:back"]
    assert chat.last[0].options[0].description == "×2 · Rs 440"
    await chat.tap("LINE:DRK-LASSI")
    assert chat.option_ids == ["QTY:1", "QTY:2", "QTY:0"]
    assert "You have 3 now" in chat.text_out
    await chat.text("5")                       # typed number = quantity, not option index
    assert chat.cart.qty_of("DRK-LASSI") == 5
    assert chat.state is ConvState.CART_REVIEW
    await chat.tap("CART:edit")
    await chat.tap("LINE:DRK-LASSI")
    await chat.tap("QTY:0")
    assert chat.cart.qty_of("DRK-LASSI") == 0
    assert "Removed Sweet Lassi." in chat.text_out
    await chat.tap("CART:edit")
    await chat.tap("LINE:MOMO-CHK-STEAM")
    await chat.text("0")
    assert chat.cart.is_empty()
    assert chat.state is ConvState.IDLE
    assert "Your cart is empty." in chat.text_out


async def test_add_mode_rejects_zero_and_big_numbers(chat: Chat) -> None:
    await chat.tap("ITEM:MOMO-CHK-STEAM")
    await chat.text("0")
    assert chat.state is ConvState.CHOOSE_QTY
    assert "from 1 to 20" in chat.text_out
    await chat.text("25")
    assert chat.state is ConvState.CHOOSE_QTY
    await chat.tap("QTY:0")
    assert chat.state is ConvState.CHOOSE_QTY
    await chat.text("7")
    assert chat.cart.qty_of("MOMO-CHK-STEAM") == 7


async def test_back_navigation(chat: Chat) -> None:
    await chat.tap("CAT:momo")
    await chat.tap("ITEM:MOMO-CHK-STEAM")
    await chat.tap("NAV:back")
    assert chat.state is ConvState.BROWSE_ITEMS
    await chat.tap("NAV:back")
    assert chat.state is ConvState.BROWSE_CATEGORIES
    await _fill_cart(chat)
    await chat.tap("CART:edit")
    await chat.tap("LINE:MOMO-CHK-STEAM")
    await chat.tap("NAV:back")
    assert chat.state is ConvState.EDIT_CART
    await chat.tap("NAV:back")
    assert chat.state is ConvState.CART_REVIEW


async def test_clear_cart_and_unknown_category(chat: Chat) -> None:
    await _fill_cart(chat)
    await chat.tap("CART:clear")
    assert chat.cart.is_empty() and chat.state is ConvState.IDLE
    await chat.tap("CAT:nope")
    assert "not available" in chat.text_out
    await chat.tap("ITEM:NOPE")
    assert "not available" in chat.text_out


async def test_categories_show_view_cart_row(chat: Chat) -> None:
    await _fill_cart(chat)
    await chat.tap("CART:add_more")
    assert chat.option_ids[-1] == "CART:view"
    assert chat.last[0].style == "list"


# ======================================================================== idempotency


async def test_duplicate_confirm_tap_creates_one_order(chat: Chat, container, sink) -> None:
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:cod")
    await chat.tap("CONFIRM:yes")
    await chat.tap("CONFIRM:yes")          # second tap, different message id
    assert len(_orders(container)) == 1
    assert "already placed" in chat.text_out
    assert len(sink.confirmed) == 1


async def test_replayed_message_id_handled_once(chat: Chat, container) -> None:
    await chat.tap("ITEM:MOMO-CHK-STEAM")
    first = await chat.tap("QTY:2", message_id="wamid.same")
    second = await chat.tap("QTY:2", message_id="wamid.same")
    assert first and second == []
    assert chat.cart.qty_of("MOMO-CHK-STEAM") == 2


async def test_replayed_confirm_after_crash_returns_same_order(chat: Chat, container,
                                                               monkeypatch) -> None:
    """Handling crashed after the order was created but before the id was claimed."""
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:cod")
    engine = container.engine
    real_save = engine._save
    monkeypatch.setattr(engine, "_save", lambda w, m: (_ for _ in ()).throw(RuntimeError()))
    await chat.tap("CONFIRM:yes", message_id="wamid.confirm")
    assert "something went wrong" in chat.text_out
    monkeypatch.setattr(engine, "_save", real_save)
    assert len(_orders(container)) == 1


# ======================================================================== payments


async def test_esewa_then_change_to_fonepay_reuses_order(pchat: Chat, pay_container) -> None:
    await _fill_cart(pchat)
    await _to_payment(pchat)
    assert pchat.option_ids == ["PAY:cod", "PAY:esewa", "PAY:fonepay"]
    await pchat.tap("PAY:esewa")
    await pchat.tap("CONFIRM:yes")
    assert pchat.state is ConvState.AWAITING_PAYMENT
    assert pchat.last[0].url_button is not None
    [order] = _orders(pay_container)
    assert order.payment_status is PaymentStatus.PENDING
    await pchat.text("change")
    assert pchat.state is ConvState.CHOOSE_PAYMENT
    assert pchat.ctx["pending_order_id"] == order.id
    assert "Rs 540" in pchat.text_out
    await pchat.tap("PAY:fonepay")
    assert pchat.state is ConvState.AWAITING_PAYMENT
    assert pchat.last[0].image_path == "/pay/fonepay/qr.png"
    orders = _orders(pay_container)
    assert len(orders) == 1 and orders[0].payment_method is PaymentMethod.FONEPAY
    await pchat.tap("PAID:fonepay")
    assert "staff will check" in pchat.text_out
    assert pay_container.orders.get(order.id).payment_claimed
    # staff confirm -> session moves to ORDER_PLACED
    await pay_container.orders.mark_paid(order.id, method=PaymentMethod.FONEPAY,
                                         payment_ref="staff")
    assert pchat.state is ConvState.ORDER_PLACED


async def test_screenshot_counts_as_fonepay_claim(pchat: Chat, pay_container) -> None:
    await _fill_cart(pchat)
    await _to_payment(pchat)
    await pchat.tap("PAY:fonepay")
    await pchat.tap("CONFIRM:yes")
    await pchat.media()
    assert pay_container.orders.get(pchat.ctx["pending_order_id"]).payment_claimed


async def test_awaiting_payment_reminder_rebuilds_link(pchat: Chat) -> None:
    await _fill_cart(pchat)
    await _to_payment(pchat)
    await pchat.tap("PAY:esewa")
    await pchat.tap("CONFIRM:yes")
    await pchat.text("hmm what now")
    assert pchat.state is ConvState.AWAITING_PAYMENT
    assert "waiting for your payment" in pchat.text_out
    assert pchat.last[0].url_button is not None


async def test_payment_failure_then_retry_same_order(pchat: Chat, pay_container) -> None:
    await _fill_cart(pchat)
    await _to_payment(pchat)
    await pchat.tap("PAY:esewa")
    await pchat.tap("CONFIRM:yes")
    order_id = pchat.ctx["pending_order_id"]
    await pay_container.orders.mark_payment_failed(order_id, reason="cancelled")
    assert pchat.state is ConvState.CHOOSE_PAYMENT
    await pchat.text("1")                       # typed option from the failure message: COD
    assert pchat.state is ConvState.ORDER_PLACED
    orders = _orders(pay_container)
    assert len(orders) == 1
    assert orders[0].status is OrderStatus.CONFIRMED
    assert orders[0].payment_method is PaymentMethod.COD


async def test_payment_start_failure_offers_other_methods(core) -> None:
    holder = {}

    def factory(orders):
        holder["p"] = FakePayments(orders)
        holder["p"].fail_for = {PaymentMethod.ESEWA}
        return holder["p"]

    c = core(payments_factory=factory)
    chat = Chat(c)
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:esewa")
    await chat.tap("CONFIRM:yes")
    assert chat.state is ConvState.CHOOSE_PAYMENT
    assert "not working" in chat.text_out
    pending = chat.ctx["pending_order_id"]
    await chat.tap("PAY:cod")
    assert chat.state is ConvState.ORDER_PLACED
    assert [o.id for o in _orders(c)] == [pending]


async def test_timeout_keeps_awaiting_payment(pchat: Chat, clock) -> None:
    await _fill_cart(pchat)
    await _to_payment(pchat)
    await pchat.tap("PAY:esewa")
    await pchat.tap("CONFIRM:yes")
    clock.advance(minutes=120)
    await pchat.text("hello?")
    assert pchat.state is ConvState.AWAITING_PAYMENT
    assert "pending_order_id" in pchat.ctx


async def test_timeout_resets_other_states_and_keeps_cart(chat: Chat, clock) -> None:
    await _fill_cart(chat)
    await chat.tap("CART:checkout")
    await chat.text("Sita Sharma")
    clock.advance(minutes=61)
    await chat.text("9800000001")      # would have been the phone, but the session expired
    assert chat.state is ConvState.IDLE
    assert "draft_name" not in chat.ctx
    assert chat.cart.qty_of("MOMO-CHK-STEAM") == 2
    clock.advance(hours=25)
    await chat.text("hi")
    assert chat.cart.is_empty()


async def test_cancel_while_awaiting_payment_cancels_unpaid_order(pchat: Chat,
                                                                  pay_container) -> None:
    await _fill_cart(pchat)
    await _to_payment(pchat)
    await pchat.tap("PAY:esewa")
    await pchat.tap("CONFIRM:yes")
    order_id = pchat.ctx["pending_order_id"]
    await pchat.text("cancel")
    assert pchat.state is ConvState.IDLE
    assert "cancelled" in pchat.text_out
    assert pay_container.orders.get(order_id).status is OrderStatus.CANCELLED
    assert pchat.ctx == {}


async def test_cancel_after_confirmation_gives_handoff_text(chat: Chat, container) -> None:
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:cod")
    await chat.tap("CONFIRM:yes")
    await chat.text("cancel")
    assert "already confirmed" in chat.text_out
    assert "9800000000" in chat.text_out
    assert _orders(container)[0].status is OrderStatus.CONFIRMED


async def test_cancel_with_cart_only_clears_cart(chat: Chat) -> None:
    await _fill_cart(chat)
    await chat.text("reset")
    assert chat.cart.is_empty()
    assert "Cart cleared" in chat.text_out


async def test_late_mark_paid_for_old_order_does_not_move_session(pchat: Chat,
                                                                  pay_container) -> None:
    await _fill_cart(pchat)
    await _to_payment(pchat)
    await pchat.tap("PAY:esewa")
    await pchat.tap("CONFIRM:yes")
    old_id = pchat.ctx["pending_order_id"]
    await pchat.text("cancel")
    await _fill_cart(pchat)
    await pchat.tap("CART:checkout")
    await pchat.tap("DETAILS:use_saved")
    await pchat.tap("PAY:esewa")
    await pchat.tap("CONFIRM:yes")
    new_id = pchat.ctx["pending_order_id"]
    assert new_id != old_id
    late = await pay_container.orders.mark_paid(old_id, method=PaymentMethod.ESEWA,
                                                payment_ref="old-1")
    assert late.payment_alert == "DOUBLE PAYMENT - refund"
    assert pchat.state is ConvState.AWAITING_PAYMENT
    assert pchat.ctx["pending_order_id"] == new_id


async def test_new_checkout_replaces_dangling_unpaid_order(pchat: Chat, pay_container) -> None:
    await _fill_cart(pchat)
    await _to_payment(pchat)
    await pchat.tap("PAY:esewa")
    await pchat.tap("CONFIRM:yes")
    old_id = pchat.ctx["pending_order_id"]
    await pchat.tap("MENU")                     # browse again instead of paying
    await _fill_cart(pchat, "DRK-LASSI", 3)
    await pchat.tap("CART:checkout")
    assert "was cancelled; this new order replaces it" in pchat.text_out
    assert pay_container.orders.get(old_id).status is OrderStatus.CANCELLED
    assert "pending_order_id" not in pchat.ctx


async def test_add_items_while_awaiting_payment_is_refused(core) -> None:
    nlu = StaticNLU(scripted={"1 coke": NLUResult(intent=Intent.ADD_ITEMS,
                                                  items=(NLUItem("DRK-COKE", 1),))})
    c = core(nlu=nlu, payments_factory=lambda orders: FakePayments(orders))
    chat = Chat(c)
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:esewa")
    await chat.tap("CONFIRM:yes")
    await chat.text("1 coke")
    assert chat.state is ConvState.AWAITING_PAYMENT
    assert "finish this payment first" in chat.text_out
    assert chat.cart.is_empty()


# ======================================================================== commands, NLU, misc


async def test_handoff_silences_bot_until_menu(chat: Chat, clock) -> None:
    await chat.text("staff")
    assert "9800000000" in chat.text_out
    assert await chat.text("hello?") == []
    await chat.text("menu")
    assert chat.state is ConvState.BROWSE_CATEGORIES
    await chat.tap("HANDOFF")
    assert await chat.text("anyone?") == []
    clock.advance(minutes=31)
    assert await chat.text("hi")


async def test_status_command(chat: Chat) -> None:
    await chat.tap("STATUS")
    assert "no orders yet" in chat.text_out
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:cod")
    await chat.tap("CONFIRM:yes")
    await chat.text("order status")
    assert "is confirmed" in chat.text_out


async def test_global_commands_in_any_state(chat: Chat) -> None:
    await _fill_cart(chat)
    await chat.tap("CART:checkout")
    await chat.text("khana")
    assert chat.state is ConvState.BROWSE_CATEGORIES
    await chat.text("Cart")
    assert chat.state is ConvState.CART_REVIEW
    await chat.text("help")
    assert "*menu*" in chat.text_out
    assert chat.option_ids[0] == "CART:checkout"


async def test_faq_answer_combined_with_state_options(core) -> None:
    nlu = StaticNLU(scripted={"delivery kati time lagcha": NLUResult(
        intent=Intent.FAQ, answer="Delivery takes 30 to 45 minutes.")})
    chat = Chat(core(nlu=nlu))
    await _fill_cart(chat)
    replies = await chat.text("delivery kati time lagcha")
    assert len(replies) == 1
    assert replies[0].text == "Delivery takes 30 to 45 minutes."
    assert chat.option_ids == ["CART:checkout", "CART:add_more", "CART:edit", "CART:clear"]
    assert chat.state is ConvState.CART_REVIEW


async def test_unknown_text_gives_state_hint(chat: Chat) -> None:
    await _fill_cart(chat)
    await chat.tap("CART:checkout")
    await chat.text("Sita Sharma")
    await chat.text("my number is secret")
    assert chat.state is ConvState.ASK_PHONE
    assert "Nepali mobile number" in chat.text_out
    await chat.text("12345")
    assert chat.state is ConvState.ASK_PHONE


async def test_unknown_text_in_idle_greets(chat: Chat) -> None:
    await chat.text("asdfgh")
    assert "Namaste" in chat.text_out and chat.option_ids == ["MENU", "HANDOFF"]


async def test_short_address_rejected(chat: Chat) -> None:
    await _fill_cart(chat)
    await chat.tap("CART:checkout")
    await chat.text("Sita Sharma")
    await chat.text("9800000001")
    await chat.text("ktm")
    assert chat.state is ConvState.ASK_ADDRESS
    assert "longer address" in chat.text_out


async def test_confirm_edit_returns_to_cart(chat: Chat) -> None:
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:cod")
    await chat.tap("CONFIRM:edit")
    assert chat.state is ConvState.CART_REVIEW


async def test_media_and_unsupported_outside_payment(chat: Chat) -> None:
    await chat.media()
    assert "only read text" in chat.text_out
    await chat.send(IncomingMessage(channel=Channel.WHATSAPP, user_id=chat.user_id,
                                    message_id="sticker-1", kind="unsupported"))
    assert "only read text" in chat.text_out


async def test_unknown_payload_and_stale_buttons(chat: Chat) -> None:
    await chat.tap("WHAT:ever")
    assert "didn't get that" in chat.text_out
    await chat.tap("PAY:cod")                 # stale button outside payment states
    assert chat.state is ConvState.IDLE
    await chat.tap("DETAILS:use_saved")
    await chat.tap("PHONE:use_wa")
    await chat.tap("QTY:2")
    assert chat.state is ConvState.BROWSE_CATEGORIES


async def test_engine_exception_gives_generic_error_and_keeps_cart(chat: Chat, container,
                                                                   monkeypatch) -> None:
    await _fill_cart(chat)

    async def boom(w):
        raise RuntimeError("bug")

    monkeypatch.setattr(container.engine, "_process", boom)
    replies = await chat.text("anything")
    assert replies[0].text.startswith("Sorry, something went wrong")
    assert chat.state is ConvState.IDLE
    assert chat.cart.qty_of("MOMO-CHK-STEAM") == 2


async def test_engine_exception_on_first_message_opens_reply_window(chat: Chat, container,
                                                                     clock,
                                                                     monkeypatch) -> None:
    """A brand-new customer whose first message crashes must still get the apology."""
    async def boom(w):
        raise RuntimeError("bug")

    monkeypatch.setattr(container.engine, "_process", boom)
    replies = await chat.text("hi")
    assert replies[0].text.startswith("Sorry, something went wrong")
    with container.session_factory() as db:
        assert repo.within_window(db, chat.channel, chat.user_id, clock())


async def test_engine_exception_refreshes_stale_reply_window(chat: Chat, container, clock,
                                                             monkeypatch) -> None:
    await chat.text("hi")
    clock.advance(hours=30)

    async def boom(w):
        raise RuntimeError("bug")

    monkeypatch.setattr(container.engine, "_process", boom)
    await chat.text("hello again")
    with container.session_factory() as db:
        assert repo.within_window(db, chat.channel, chat.user_id, clock())


async def test_nlu_exception_falls_back(core) -> None:
    class BrokenNLU(StaticNLU):
        async def understand(self, text, ctx):
            raise TimeoutError

    chat = Chat(core(nlu=BrokenNLU()))
    await _fill_cart(chat)
    await chat.text("blah blah")
    assert "didn't get that" in chat.text_out


async def test_profile_name_used_in_greeting(chat: Chat) -> None:
    await chat.send(IncomingMessage(channel=Channel.WHATSAPP, user_id=chat.user_id,
                                    message_id="p1", kind="text", text="hi",
                                    profile_name="Maya Tamang"))
    assert chat.text_out.startswith("Namaste Maya 🙏")


def test_check_messages_detects_violations() -> None:
    ok = OutgoingMessage(text="x", options=[Option("A", "a")])
    assert check_messages([ok]) == []
    bad = OutgoingMessage(text="x" * 1001,
                          options=[Option(f"ID:{i}", "t" * 21, "d" * 73) for i in range(11)])
    problems = check_messages([bad, ok, ok])
    assert any("messages" in p for p in problems)
    assert any("text" in p for p in problems)
    assert any("options" in p for p in problems)
    assert any("title" in p for p in problems)
    assert any("description" in p for p in problems)
    assert check_messages([OutgoingMessage(text="x", options=[Option("ä", "a")])])


# ======================================================================== QA regressions

@pytest.mark.parametrize("typed", ["-3", "+3", "3-", "#3"])
async def test_signed_or_decorated_numbers_are_not_quantities(chat: Chat, typed: str) -> None:
    await chat.tap("ITEM:MOMO-CHK-STEAM")
    await chat.text(typed)
    assert chat.state is ConvState.CHOOSE_QTY
    assert chat.cart.is_empty()
    assert "from 1 to 20" in chat.text_out


async def test_negative_number_in_edit_mode_does_not_change_line(chat: Chat) -> None:
    await _fill_cart(chat, qty=5)
    await chat.tap("CART:edit")
    await chat.tap("LINE:MOMO-CHK-STEAM")
    await chat.text("-1")
    assert chat.state is ConvState.CHOOSE_QTY
    assert chat.cart.qty_of("MOMO-CHK-STEAM") == 5


async def test_add_reports_real_quantity_when_capped(chat: Chat) -> None:
    await _fill_cart(chat, qty=15)
    await _fill_cart(chat, qty=10)
    assert chat.cart.qty_of("MOMO-CHK-STEAM") == 20
    assert "Added 10 x" not in chat.text_out
    assert "20" in chat.text_out.split("\n")[0]


async def test_typed_add_reports_real_quantity_when_capped(core) -> None:
    nlu = StaticNLU(scripted={"15 chicken momo": NLUResult(
        intent=Intent.ADD_ITEMS, items=(NLUItem("MOMO-CHK-STEAM", 15),), source="llm")})
    chat = Chat(core(nlu=nlu))
    await chat.text("15 chicken momo")
    await chat.text("15 chicken momo")
    assert chat.cart.qty_of("MOMO-CHK-STEAM") == 20
    assert chat.last[0].text.startswith("✅ Added Chicken Steam Momo (now 20, max 20).")


async def test_cancel_after_fonepay_claim_keeps_order_for_staff(pchat: Chat,
                                                                pay_container) -> None:
    await _fill_cart(pchat)
    await _to_payment(pchat)
    await pchat.tap("PAY:fonepay")
    await pchat.tap("CONFIRM:yes")
    order_id = pchat.ctx["pending_order_id"]
    await pchat.tap("PAID:fonepay")
    await pchat.text("cancel")
    order = pay_container.orders.get(order_id)
    assert order.status is OrderStatus.AWAITING_PAYMENT
    assert order.payment_claimed
    assert "9800000000" in pchat.text_out
    # staff can still confirm the payment and the session follows the order
    assert pchat.ctx["pending_order_id"] == order_id
    await pay_container.orders.mark_paid(order_id, method=PaymentMethod.FONEPAY,
                                         payment_ref="staff")
    assert pchat.state is ConvState.ORDER_PLACED


@pytest.mark.parametrize("typed", ["change", "change payment"])
async def test_change_on_confirm_screen_picks_payment_not_note(chat: Chat, typed: str) -> None:
    await _fill_cart(chat)
    await _to_payment(chat)
    await chat.tap("PAY:cod")
    assert chat.state is ConvState.CONFIRM_ORDER
    await chat.text(typed)
    assert chat.state is ConvState.CHOOSE_PAYMENT
    assert "note" not in chat.ctx


@pytest.mark.parametrize("typed", ["checkout", "Hello", "yes", "ok"])
async def test_command_words_are_not_accepted_as_names(chat: Chat, typed: str) -> None:
    await _fill_cart(chat)
    await chat.tap("CART:checkout")
    await chat.text(typed)
    assert chat.state is ConvState.ASK_NAME
    assert "draft_name" not in chat.ctx
