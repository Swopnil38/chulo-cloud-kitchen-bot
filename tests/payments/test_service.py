"""Verified payment events (apply_check) and periodic reconciliation."""
from __future__ import annotations

import httpx
import respx

from app.contracts import OrderStatus, PaymentMethod, PaymentStatus
from app.core.orders import DOUBLE_PAYMENT_ALERT
from app.payments import store
from app.payments.base import ProviderCheck
from app.payments.reconcile import UNCLEAR_ALERT
from app.payments.service import AMOUNT_MISMATCH_ALERT
from tests.payments.conftest import ESEWA_STATUS, KHALTI_BASE, make_order

LOOKUP = KHALTI_BASE + "epayment/lookup/"


def _esewa_attempt(pc, order):
    payment = pc.payments.provider(PaymentMethod.ESEWA).new_attempt(order)
    pc.orders.set_payment_pending(order.id)
    return payment


async def test_completed_with_matching_amount_marks_paid_once(pc, svc) -> None:
    order = make_order(pc)
    payment = _esewa_attempt(pc, order)
    check = ProviderCheck("completed", "REF1", 540, {"status": "COMPLETE"})
    view = await svc.apply_check(payment, check)
    assert view.payment_status is PaymentStatus.PAID
    assert view.paid_ref == payment.provider_ref
    assert view.status is OrderStatus.CONFIRMED
    row = store.get(pc.session_factory, payment.id)
    assert (row.status, row.provider_txn_id) == ("completed", "REF1")
    assert row.verified_at is not None
    # a second callback / poller run changes nothing
    again = await svc.apply_check(payment, check)
    assert again.payment_alert is None
    assert len(pc.sink.confirmed) == 1
    assert len([s for s in pc.notifier.sent if "received" in s[2][0].text]) == 1


async def test_completed_with_wrong_amount_fails_and_alerts(pc, svc) -> None:
    order = make_order(pc)
    payment = _esewa_attempt(pc, order)
    view = await svc.apply_check(payment, ProviderCheck("completed", "R", 54, {}))
    assert view.payment_status is PaymentStatus.FAILED
    assert view.status is OrderStatus.AWAITING_PAYMENT
    assert pc.orders.get(order.id).payment_alert == AMOUNT_MISMATCH_ALERT
    assert store.get(pc.session_factory, payment.id).status == "failed"
    assert pc.sink.confirmed == []
    # missing / fractional amount is also not paid
    order2 = make_order(pc, user="9779800000002")
    p2 = _esewa_attempt(pc, order2)
    v2 = await svc.apply_check(p2, ProviderCheck("completed", "R", None, {}))
    assert v2.payment_status is PaymentStatus.FAILED


async def test_failed_check_marks_failed_once_and_never_downgrades(pc, svc) -> None:
    order = make_order(pc)
    payment = _esewa_attempt(pc, order)
    view = await svc.apply_check(payment, ProviderCheck("cancelled", None, None, {}))
    assert view.payment_status is PaymentStatus.FAILED
    sent = len(pc.notifier.sent)
    await svc.apply_check(payment, ProviderCheck("cancelled", None, None, {}))
    assert len(pc.notifier.sent) == sent  # only once per payment

    order2 = make_order(pc, user="9779800000002")
    p2 = _esewa_attempt(pc, order2)
    await svc.apply_check(p2, ProviderCheck("completed", "R", 540, {}))
    after = await svc.apply_check(p2, ProviderCheck("expired", None, None, {}))
    assert after.payment_status is PaymentStatus.PAID
    assert store.get(pc.session_factory, p2.id).status == "completed"


async def test_failure_of_older_attempt_is_ignored(pc, svc) -> None:
    order = make_order(pc)
    old = _esewa_attempt(pc, order)
    _esewa_attempt(pc, order)  # newer attempt
    view = await svc.apply_check(old, ProviderCheck("cancelled", None, None, {}))
    assert view.payment_status is PaymentStatus.PENDING


async def test_cancelled_reused_khalti_session_fails_the_order(pc, svc) -> None:
    # Khalti (session 1) -> eSewa (link opened) -> back to Khalti, which reuses session 1.
    # The eSewa row is the newest row overall, but cancelling on Khalti must still fail it.
    order = make_order(pc, PaymentMethod.KHALTI)
    khalti = store.create(pc.session_factory, order=order, provider="khalti",
                          provider_ref="pidx-reused", status="initiated", now=svc.clock())
    pc.orders.change_method(order.id, PaymentMethod.ESEWA)
    _esewa_attempt(pc, pc.orders.get(order.id))
    pc.orders.change_method(order.id, PaymentMethod.KHALTI)
    pc.orders.set_payment_pending(order.id)
    view = await svc.apply_check(khalti, ProviderCheck("cancelled", None, None, {}))
    assert view.payment_status is PaymentStatus.FAILED


async def test_pending_keeps_row_open(pc, svc) -> None:
    order = make_order(pc)
    payment = _esewa_attempt(pc, order)
    await svc.apply_check(payment, ProviderCheck("pending", None, None, {"status": "PENDING"}))
    assert store.get(pc.session_factory, payment.id).status == "pending"
    await svc.apply_check(payment, ProviderCheck("unknown", None, None, {}))
    assert store.get(pc.session_factory, payment.id).status == "pending"


async def test_pay_with_two_methods_raises_double_payment_alert(pc, svc) -> None:
    order = make_order(pc)
    esewa = _esewa_attempt(pc, order)
    await svc.apply_check(esewa, ProviderCheck("completed", "E1", 540, {}))
    khalti = store.create(pc.session_factory, order=order, provider="khalti",
                          provider_ref="pidx9", status="initiated", now=svc.clock())
    view = await svc.apply_check(khalti, ProviderCheck("completed", "K1", 540, {}))
    assert view.payment_alert == DOUBLE_PAYMENT_ALERT
    assert view.paid_ref == esewa.provider_ref
    assert len(pc.sink.confirmed) == 1


# ---------------------------------------------------------------- reconcile


@respx.mock
async def test_reconcile_pays_closed_browser_and_expires_stale(pc, svc, clock) -> None:
    paid_order = make_order(pc)
    paid_attempt = _esewa_attempt(pc, paid_order)
    khalti_order = make_order(pc, PaymentMethod.KHALTI, user="9779800000002")
    store.create(pc.session_factory, order=khalti_order, provider="khalti",
                 provider_ref="pidx1", status="initiated", now=clock())

    def esewa_status(request: httpx.Request) -> httpx.Response:
        uuid = request.url.params["transaction_uuid"]
        return httpx.Response(200, json={"transaction_uuid": uuid, "status": "COMPLETE",
                                         "total_amount": "540.0", "ref_id": "R"})

    respx.get(ESEWA_STATUS).mock(side_effect=esewa_status)
    respx.post(LOOKUP).mock(return_value=httpx.Response(200, json={
        "pidx": "pidx1", "status": "Initiated", "total_amount": 54000}))
    clock.advance(minutes=2)
    await svc.reconcile()
    assert pc.orders.get(paid_order.id).payment_status is PaymentStatus.PAID
    assert store.get(pc.session_factory, paid_attempt.id).status == "completed"
    assert pc.orders.get(khalti_order.id).status is OrderStatus.AWAITING_PAYMENT

    # 46 minutes later the Khalti session was never paid -> expired quietly
    clock.advance(minutes=46)
    sent = len(pc.notifier.sent)
    await svc.reconcile()
    row = store.get_by_ref(pc.session_factory, "khalti", "pidx1")
    assert row.status == "expired"
    assert pc.orders.get(khalti_order.id).payment_status is PaymentStatus.FAILED
    assert len(pc.notifier.sent) == sent  # no extra (billable) message

    # after ORDER_PAYMENT_TIMEOUT_MINUTES the unpaid order is cancelled and the customer told
    clock.advance(minutes=15)
    await svc.reconcile()
    assert pc.orders.get(khalti_order.id).status is OrderStatus.CANCELLED
    assert "cancelled" in pc.notifier.sent[-1][2][0].text.lower()


@respx.mock
async def test_reconcile_late_payment_after_cancel_alerts(pc, svc, clock) -> None:
    order = make_order(pc)
    attempt = _esewa_attempt(pc, order)
    await pc.orders.cancel(order.id, reason="customer", notify=False)
    respx.get(ESEWA_STATUS).mock(return_value=httpx.Response(200, json={
        "transaction_uuid": attempt.provider_ref, "status": "COMPLETE", "total_amount": 540}))
    await svc.reconcile()
    view = pc.orders.get(order.id)
    assert view.status is OrderStatus.CANCELLED
    assert view.payment_alert == DOUBLE_PAYMENT_ALERT


@respx.mock
async def test_reconcile_skips_manual_and_survives_errors(pc, svc, clock) -> None:
    fone = make_order(pc, PaymentMethod.FONEPAY)
    await pc.payments.start(fone)
    pc.orders.set_payment_claimed(fone.id)
    order = make_order(pc, user="9779800000002")
    _esewa_attempt(pc, order)
    respx.get(ESEWA_STATUS).mock(side_effect=httpx.ConnectError("offline"))
    clock.advance(minutes=120)
    await svc.reconcile()  # must not raise
    assert store.get_by_ref(pc.session_factory, "fonepay", fone.order_ref).status == "pending"
    # claimed Fonepay orders are left for staff
    assert pc.orders.get(fone.id).status is OrderStatus.AWAITING_PAYMENT
    assert pc.orders.get(order.id).status is OrderStatus.CANCELLED


async def test_abandoned_attempt_of_another_method_does_not_fail_the_order(pc, svc) -> None:
    # Fonepay -> eSewa (link opened) -> back to Fonepay, paid and claimed. The eSewa row is the
    # newest payments row, but its expiry must not fail the order or drop the claim.
    order = make_order(pc, PaymentMethod.FONEPAY)
    await svc.start(order)
    pc.orders.change_method(order.id, PaymentMethod.ESEWA)
    esewa = _esewa_attempt(pc, pc.orders.get(order.id))
    back = pc.orders.change_method(order.id, PaymentMethod.FONEPAY)
    await svc.start(back)
    pc.orders.set_payment_claimed(order.id)
    sent = len(pc.notifier.sent)
    view = await svc.apply_check(esewa, ProviderCheck("expired", None, None, {}))
    assert view.payment_status is PaymentStatus.PENDING
    assert view.payment_claimed is True
    assert len(pc.notifier.sent) == sent
    assert store.get(pc.session_factory, esewa.id).status == "expired"
    # a wrong-amount answer for the abandoned method alerts staff but keeps the order open
    khalti = store.create(pc.session_factory, order=order, provider="khalti",
                          provider_ref="pidx-old", status="initiated", now=svc.clock())
    view = await svc.apply_check(khalti, ProviderCheck("completed", "K", 5, {}))
    assert view.payment_status is PaymentStatus.PENDING and view.payment_claimed is True
    assert view.payment_alert == AMOUNT_MISMATCH_ALERT


@respx.mock
async def test_reconcile_keeps_polling_a_payment_the_provider_reports_pending(pc, svc,
                                                                            clock) -> None:
    # eSewa AMBIGUOUS / PENDING can settle hours later: the attempt must not be closed at
    # 45 minutes, and if it never settles staff are told to check the provider app
    order = make_order(pc)
    attempt = _esewa_attempt(pc, order)
    answer = {"status": "AMBIGUOUS"}

    def esewa_status(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"transaction_uuid": attempt.provider_ref,
                                         "total_amount": "540.0", "ref_id": "R", **answer})

    respx.get(ESEWA_STATUS).mock(side_effect=esewa_status)
    clock.advance(minutes=50)
    await svc.reconcile()
    assert store.get(pc.session_factory, attempt.id).status == "pending"
    clock.advance(minutes=30)  # past the order timeout, but the money may still arrive
    await svc.reconcile()
    assert pc.orders.get(order.id).status is OrderStatus.AWAITING_PAYMENT
    answer["status"] = "COMPLETE"  # settles late: the order is confirmed, nothing to refund
    await svc.reconcile()
    assert store.get(pc.session_factory, attempt.id).status == "completed"
    view = pc.orders.get(order.id)
    assert (view.status, view.payment_status) == (OrderStatus.CONFIRMED, PaymentStatus.PAID)
    assert view.payment_alert is None

    other = make_order(pc, user="9779800000002")
    stuck = _esewa_attempt(pc, other)
    attempt = stuck
    answer["status"] = "PENDING"
    clock.advance(hours=3, minutes=1)
    await svc.reconcile()
    assert store.get(pc.session_factory, stuck.id).status == "expired"
    assert pc.orders.get(other.id).payment_alert == UNCLEAR_ALERT
    await svc.reconcile()  # attempt closed: now the unpaid order times out
    assert pc.orders.get(other.id).status is OrderStatus.CANCELLED


@respx.mock
async def test_reconcile_does_not_cancel_an_order_while_the_wallet_page_is_open(pc, svc,
                                                                               clock) -> None:
    order = make_order(pc)
    clock.advance(minutes=55)  # customer opens the pay link just before the order timeout
    attempt = _esewa_attempt(pc, pc.orders.get(order.id))
    respx.get(ESEWA_STATUS).mock(return_value=httpx.Response(200, json={
        "transaction_uuid": attempt.provider_ref, "status": "NOT_FOUND"}))
    clock.advance(minutes=10)
    await svc.reconcile()
    assert pc.orders.get(order.id).status is OrderStatus.AWAITING_PAYMENT
    clock.advance(minutes=46)  # attempt abandoned: closed quietly, then the order expires
    await svc.reconcile()
    await svc.reconcile()
    assert store.get(pc.session_factory, attempt.id).status == "expired"
    assert pc.orders.get(order.id).status is OrderStatus.CANCELLED
