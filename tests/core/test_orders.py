"""OrderService: creation, confirm-once, payment events, status changes, expiry."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.contracts import (
    Channel,
    ConvState,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
    SinkResult,
)
from app.core.cart import Cart
from app.core.orders import (
    DOUBLE_PAYMENT_ALERT,
    PAID_ONLINE_ALERT,
    REFUND_ALERT,
    InvalidTransition,
    OrderNotFound,
)
from app.db import repo
from app.db.models import Order, Payment

USER = "9779800000001"


def _cart(*lines: tuple[str, int]) -> Cart:
    cart = Cart()
    for code, qty in lines or (("MOMO-CHK-STEAM", 2),):
        cart.add(code, qty)
    return cart


def _create(c, method=PaymentMethod.ESEWA, user=USER, source=None, channel=Channel.WHATSAPP,
            cart=None):
    return c.orders.create_order(channel=channel, user_id=user, cart=cart or _cart(),
                                 name="Sita Sharma", phone="9800000001",
                                 address="Baneshwor, near Everest Bank", note="less spicy",
                                 method=method, source_message_id=source)


def _set_session(c, order_id: int | None, state: ConvState = ConvState.AWAITING_PAYMENT,
                 user=USER) -> None:
    with c.session_factory() as db, db.begin():
        sess = repo.get_or_create_session(db, Channel.WHATSAPP, user)
        sess.state = state.value
        sess.context_json = json.dumps({"pending_order_id": order_id} if order_id else {})


def _session(c, user=USER) -> tuple[ConvState, dict]:
    with c.session_factory() as db, db.begin():
        sess = repo.get_or_create_session(db, Channel.WHATSAPP, user)
        return ConvState(sess.state), json.loads(sess.context_json)


def _add_payment(c, order_id: int, ref: str, provider="esewa") -> None:
    with c.session_factory() as db, db.begin():
        db.add(Payment(order_id=order_id, provider=provider, provider_ref=ref, amount=540,
                       status="pending"))


# ---------------------------------------------------------------- creation


def test_create_order_snapshots_and_saves_customer(container) -> None:
    view = _create(container, cart=_cart(("MOMO-CHK-STEAM", 2), ("DRK-COKE", 1)))
    assert view.order_ref == "CK-261219-001"
    assert view.status is OrderStatus.AWAITING_PAYMENT
    assert view.payment_status is PaymentStatus.UNPAID
    assert (view.subtotal, view.delivery_fee, view.total) == (520, 100, 620)
    assert [(ln.item_code, ln.qty, ln.line_total) for ln in view.lines] == [
        ("MOMO-CHK-STEAM", 2, 440), ("DRK-COKE", 1, 80)]
    assert view.note == "less spicy"
    with container.session_factory() as db:
        cust = repo.get_or_create_customer(db, Channel.WHATSAPP, USER)
        assert (cust.name, cust.phone) == ("Sita Sharma", "9800000001")


def test_create_order_replay_guard(container) -> None:
    a = _create(container, source="wamid.1")
    b = _create(container, source="wamid.1")
    assert a.id == b.id
    assert _create(container, source="wamid.2").order_ref == "CK-261219-002"


def test_create_order_refuses_empty_cart(container) -> None:
    with pytest.raises(ValueError):
        container.orders.create_order(channel=Channel.CLI, user_id="u", cart=Cart(), name="A b",
                                      phone="9800000001", address="Somewhere long",
                                      note=None, method=PaymentMethod.COD)


def test_create_order_retries_on_ref_conflict(container, monkeypatch) -> None:
    _create(container)
    real = repo.next_order_ref
    calls = {"n": 0}

    def flaky(db, prefix, day):
        calls["n"] += 1
        if calls["n"] == 1:
            return "CK-261219-001"  # already taken -> IntegrityError -> retry
        return real(db, prefix, day)

    monkeypatch.setattr(repo, "next_order_ref", flaky)
    view = _create(container)
    assert view.order_ref == "CK-261219-002"
    assert calls["n"] == 2


def test_create_order_gives_up_after_three_conflicts(container, monkeypatch) -> None:
    _create(container)
    monkeypatch.setattr(repo, "next_order_ref", lambda db, p, d: "CK-261219-001")
    with pytest.raises(IntegrityError):
        _create(container)


def test_order_ref_uses_kathmandu_date(container, clock) -> None:
    clock.now = clock.now.replace(hour=18, minute=20)  # 00:05 next day in Kathmandu
    assert _create(container).order_ref == "CK-261220-001"


# ---------------------------------------------------------------- confirmation


async def test_confirm_cod_runs_sink_once(container, sink) -> None:
    view = _create(container, method=PaymentMethod.COD)
    done = await container.orders.confirm_cod(view.id)
    assert done.status is OrderStatus.CONFIRMED
    assert done.payment_status is PaymentStatus.COD_DUE
    assert done.excel_written and done.print_count == 1
    again = await container.orders.confirm_cod(view.id)
    assert again.print_count == 1
    assert len(sink.confirmed) == 1


async def test_concurrent_confirm_runs_sink_once(container, sink) -> None:
    view = _create(container)
    results = await asyncio.gather(*(container.orders._confirm(view.id) for _ in range(5)))
    assert all(r.status is OrderStatus.CONFIRMED for r in results)
    assert len(sink.confirmed) == 1


async def test_sink_failures_are_stored_not_raised(container, sink) -> None:
    sink.result = SinkResult(excel_ok=False, printed=False, print_error="paper out",
                             excel_error="locked")
    view = await container.orders.confirm_cod(_create(container, PaymentMethod.COD).id)
    assert view.status is OrderStatus.CONFIRMED
    assert not view.excel_written and view.print_error == "paper out"

    sink.raise_on_confirm = True
    view2 = await container.orders.confirm_cod(_create(container, PaymentMethod.COD).id)
    assert view2.status is OrderStatus.CONFIRMED
    assert "printer on fire" in view2.print_error


async def test_confirm_cod_on_cancelled_order_raises(container) -> None:
    view = _create(container, PaymentMethod.COD)
    await container.orders.cancel(view.id, notify=False)
    with pytest.raises(InvalidTransition):
        await container.orders.confirm_cod(view.id)


# ---------------------------------------------------------------- mark_paid


async def test_mark_paid_confirms_notifies_and_moves_session(container, sink) -> None:
    view = _create(container)
    _set_session(container, view.id)
    paid = await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA,
                                            payment_ref="CK-261219-001-1")
    assert paid.payment_status is PaymentStatus.PAID
    assert paid.status is OrderStatus.CONFIRMED
    assert paid.paid_ref == "CK-261219-001-1"
    assert len(sink.confirmed) == 1
    state, ctx = _session(container)
    assert state is ConvState.ORDER_PLACED and "pending_order_id" not in ctx
    channel, user, msgs = container.notifier.sent[-1]
    assert (channel, user) == (Channel.WHATSAPP, USER)
    assert "received" in msgs[0].text


async def test_mark_paid_same_ref_is_noop(container, sink) -> None:
    view = _create(container)
    await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA, payment_ref="r1")
    sent = len(container.notifier.sent)
    again = await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA,
                                             payment_ref="r1")
    assert again.payment_alert is None
    assert len(sink.confirmed) == 1
    assert len(container.notifier.sent) == sent


async def test_mark_paid_second_ref_sets_alert(container, sink) -> None:
    view = _create(container)
    await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA, payment_ref="r1")
    second = await container.orders.mark_paid(view.id, method=PaymentMethod.KHALTI,
                                              payment_ref="pidx-2")
    assert second.payment_alert == DOUBLE_PAYMENT_ALERT
    assert second.paid_ref == "r1" and second.payment_method is PaymentMethod.ESEWA
    assert len(sink.confirmed) == 1


async def test_mark_paid_after_cancel_sets_alert(container, sink) -> None:
    view = _create(container)
    await container.orders.cancel(view.id, notify=False)
    after = await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA,
                                             payment_ref="r1")
    assert after.status is OrderStatus.CANCELLED
    assert after.payment_alert == DOUBLE_PAYMENT_ALERT
    assert after.payment_status is not PaymentStatus.PAID
    assert sink.confirmed == []


async def test_mark_paid_with_other_method_is_accepted(container) -> None:
    view = _create(container, PaymentMethod.ESEWA)
    container.orders.change_method(view.id, PaymentMethod.KHALTI)
    paid = await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA,
                                            payment_ref="esewa-late")
    assert paid.payment_method is PaymentMethod.ESEWA
    assert paid.payment_status is PaymentStatus.PAID
    assert paid.payment_alert is None


async def test_online_payment_after_cod_confirmation_flags_no_cash(container, sink) -> None:
    view = _create(container, PaymentMethod.COD)
    await container.orders.confirm_cod(view.id)
    paid = await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA,
                                            payment_ref="r1")
    assert paid.payment_status is PaymentStatus.PAID
    assert paid.payment_alert == PAID_ONLINE_ALERT
    assert len(sink.confirmed) == 1


async def test_late_mark_paid_for_old_order_does_not_move_session(container) -> None:
    old = _create(container)
    new = _create(container)
    _set_session(container, new.id)
    await container.orders.mark_paid(old.id, method=PaymentMethod.ESEWA, payment_ref="old")
    state, ctx = _session(container)
    assert state is ConvState.AWAITING_PAYMENT and ctx["pending_order_id"] == new.id


async def test_mark_paid_unknown_order(container) -> None:
    with pytest.raises(OrderNotFound):
        await container.orders.mark_paid(999, method=PaymentMethod.ESEWA, payment_ref="x")


# ---------------------------------------------------------------- mark_payment_failed


async def test_mark_payment_failed_moves_to_choose_payment(container) -> None:
    view = _create(container)
    _add_payment(container, view.id, "a1")
    _set_session(container, view.id)
    failed = await container.orders.mark_payment_failed(view.id, payment_ref="a1",
                                                        reason="cancelled by user")
    assert failed.payment_status is PaymentStatus.FAILED
    assert failed.status is OrderStatus.AWAITING_PAYMENT
    state, ctx = _session(container)
    assert state is ConvState.CHOOSE_PAYMENT and ctx["pending_order_id"] == view.id
    msg = container.notifier.sent[-1][2][0]
    assert "not completed" in msg.text
    assert [o.id for o in msg.options] == [
        f"PAY:{m.value}" for m in container.payments.available_methods()]


async def test_mark_payment_failed_noop_when_paid(container) -> None:
    view = _create(container)
    _add_payment(container, view.id, "a1")
    await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA, payment_ref="a1")
    sent = len(container.notifier.sent)
    after = await container.orders.mark_payment_failed(view.id, payment_ref="a1")
    assert after.payment_status is PaymentStatus.PAID
    assert len(container.notifier.sent) == sent


async def test_mark_payment_failed_noop_for_old_attempt(container) -> None:
    view = _create(container)
    _add_payment(container, view.id, "a1")
    _add_payment(container, view.id, "a2")
    after = await container.orders.mark_payment_failed(view.id, payment_ref="a1")
    assert after.payment_status is PaymentStatus.UNPAID
    failed = await container.orders.mark_payment_failed(view.id, payment_ref="a2", notify=False)
    assert failed.payment_status is PaymentStatus.FAILED


async def test_staff_reject_without_ref(container) -> None:
    view = _create(container, PaymentMethod.FONEPAY)
    container.orders.set_payment_claimed(view.id)
    failed = await container.orders.mark_payment_failed(view.id, reason="Payment not found")
    assert failed.payment_status is PaymentStatus.FAILED
    assert not failed.payment_claimed


# ---------------------------------------------------------------- small setters


def test_payment_pending_claimed_alert_and_change_method(container) -> None:
    o = container.orders
    view = _create(container, PaymentMethod.FONEPAY)
    o.set_payment_pending(view.id)
    assert o.get(view.id).payment_status is PaymentStatus.PENDING
    o.set_payment_claimed(view.id)
    assert o.get(view.id).payment_claimed
    changed = o.change_method(view.id, PaymentMethod.KHALTI)
    assert changed.payment_method is PaymentMethod.KHALTI
    assert changed.payment_status is PaymentStatus.UNPAID and not changed.payment_claimed
    with container.session_factory() as db, db.begin():
        db.get(Order, view.id).payment_alert = "X"
    o.clear_payment_alert(view.id)
    assert o.get(view.id).payment_alert is None
    assert o.get_by_ref(view.order_ref).id == view.id
    assert o.get(12345) is None


async def test_set_payment_pending_does_not_downgrade_paid(container) -> None:
    view = _create(container)
    await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA, payment_ref="r")
    container.orders.set_payment_pending(view.id)
    assert container.orders.get(view.id).payment_status is PaymentStatus.PAID
    with pytest.raises(InvalidTransition):
        container.orders.change_method(view.id, PaymentMethod.KHALTI)


# ---------------------------------------------------------------- status and cancel


async def test_status_transitions_and_notifications(container) -> None:
    o = container.orders
    view = await o.confirm_cod(_create(container, PaymentMethod.COD).id)
    n0 = len(container.notifier.sent)
    await o.set_status(view.id, OrderStatus.PREPARING)
    await o.set_status(view.id, OrderStatus.READY)
    assert len(container.notifier.sent) == n0        # WhatsApp default: only out_for_delivery
    await o.set_status(view.id, OrderStatus.OUT_FOR_DELIVERY)
    msg = container.notifier.sent[-1][2][0]
    assert msg.optional and "out for delivery" in msg.text
    done = await o.set_status(view.id, OrderStatus.DELIVERED)
    assert done.payment_status is PaymentStatus.PAID and done.paid_ref == "cash"
    with pytest.raises(InvalidTransition):
        await o.set_status(view.id, OrderStatus.PREPARING)
    with pytest.raises(InvalidTransition):
        await o.cancel(view.id)


async def test_messenger_gets_more_notifications(container) -> None:
    o = container.orders
    view = await o.confirm_cod(_create(container, PaymentMethod.COD,
                                       channel=Channel.MESSENGER).id)
    n0 = len(container.notifier.sent)
    await o.set_status(view.id, OrderStatus.PREPARING)
    await o.set_status(view.id, OrderStatus.READY)
    assert len(container.notifier.sent) == n0 + 1


async def test_invalid_skip_transition(container) -> None:
    view = _create(container)
    with pytest.raises(InvalidTransition):
        await container.orders.set_status(view.id, OrderStatus.READY)


async def test_set_status_confirmed_uses_confirm_once(container, sink) -> None:
    view = _create(container)
    await container.orders.set_status(view.id, OrderStatus.CONFIRMED, notify=False)
    assert len(sink.confirmed) == 1


async def test_cancel_notifies_and_resets_pending_session(container) -> None:
    view = _create(container)
    _set_session(container, view.id)
    cancelled = await container.orders.cancel(view.id, reason="staff")
    assert cancelled.status is OrderStatus.CANCELLED
    assert _session(container)[0] is ConvState.IDLE
    assert "cancelled" in container.notifier.sent[-1][2][0].text
    again = await container.orders.cancel(view.id)
    assert again.status is OrderStatus.CANCELLED


async def test_set_status_cancelled_delegates_to_cancel(container) -> None:
    view = _create(container)
    out = await container.orders.set_status(view.id, OrderStatus.CANCELLED, notify=False)
    assert out.status is OrderStatus.CANCELLED


# ---------------------------------------------------------------- expiry


async def test_expire_unpaid(container, clock) -> None:
    o = container.orders
    old = _create(container, user="u-old")
    claimed = _create(container, PaymentMethod.FONEPAY, user="u-claimed")
    o.set_payment_claimed(claimed.id)
    cod = await o.confirm_cod(_create(container, PaymentMethod.COD, user="u-cod").id)
    _set_session(container, old.id, user="u-old")
    clock.advance(minutes=61)
    young = _create(container, user="u-young")
    n = await o.expire_unpaid(older_than_minutes=60)
    assert n == 1
    assert o.get(old.id).status is OrderStatus.CANCELLED
    assert o.get(claimed.id).status is OrderStatus.AWAITING_PAYMENT
    assert o.get(young.id).status is OrderStatus.AWAITING_PAYMENT
    assert o.get(cod.id).status is OrderStatus.CONFIRMED
    assert _session(container, "u-old")[0] is ConvState.IDLE
    assert "not received" in container.notifier.sent[-1][2][0].text
    assert await o.expire_unpaid(older_than_minutes=60) == 0


# ---------------------------------------------------------------- kitchen helpers


async def test_reprint_updates_print_fields(container, sink) -> None:
    view = await container.orders.confirm_cod(_create(container, PaymentMethod.COD).id)
    sink.reprint_result = SinkResult(excel_ok=False, printed=False, print_error="offline")
    await container.orders.reprint(view.id)
    after = container.orders.get(view.id)
    assert after.print_error == "offline" and after.print_count == 1 and after.excel_written
    sink.reprint_result = SinkResult(excel_ok=True, printed=True)
    await container.orders.reprint(view.id)
    after = container.orders.get(view.id)
    assert after.print_error is None and after.print_count == 2


async def test_retry_pending_excel(container, sink) -> None:
    sink.result = SinkResult(excel_ok=False, printed=True, excel_error="locked")
    view = await container.orders.confirm_cod(_create(container, PaymentMethod.COD).id)
    _create(container)  # unconfirmed: never written
    sink.retry_ok = False
    assert await container.orders.retry_pending_excel() == 0
    sink.retry_ok = True
    assert await container.orders.retry_pending_excel() == 1
    assert container.orders.get(view.id).excel_written
    assert await container.orders.retry_pending_excel() == 0


async def test_board_and_stats(container, clock) -> None:
    o = container.orders
    a = await o.confirm_cod(_create(container, PaymentMethod.COD).id)
    b = _create(container)
    c = await o.confirm_cod(_create(container, PaymentMethod.COD).id)
    await o.cancel(c.id, notify=False)
    board = o.list_board(clock.now.date())
    assert {v.id for v in board} == {a.id, b.id, c.id}
    assert o.today_stats() == (1, a.total)
    clock.advance(days=1)
    assert {v.id for v in o.list_board((clock.now + timedelta(hours=6)).date())} == {a.id, b.id}


async def test_cancel_after_online_payment_flags_refund(container) -> None:
    view = _create(container)
    await container.orders.mark_paid(view.id, method=PaymentMethod.ESEWA, payment_ref="e-1")
    cancelled = await container.orders.cancel(view.id, reason="staff", notify=False)
    assert cancelled.status is OrderStatus.CANCELLED
    assert cancelled.payment_alert == REFUND_ALERT


async def test_cancel_cod_order_sets_no_refund_alert(container) -> None:
    view = _create(container, method=PaymentMethod.COD)
    await container.orders.confirm_cod(view.id)
    cancelled = await container.orders.cancel(view.id, notify=False)
    assert cancelled.payment_alert is None
