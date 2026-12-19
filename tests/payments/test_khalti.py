"""Khalti ePayment: initiate (paisa), lookup status mapping, session reuse."""
from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest
import respx

from app.contracts import PaymentMethod, PaymentStatus
from app.payments import store
from app.payments.base import PaymentError
from app.payments.khalti import KhaltiProvider, paisa_to_npr
from tests.payments.conftest import KHALTI_BASE, make_order

INIT = KHALTI_BASE + "epayment/initiate/"
LOOKUP = KHALTI_BASE + "epayment/lookup/"


def _provider(pc) -> KhaltiProvider:
    p = pc.payments.provider(PaymentMethod.KHALTI)
    assert isinstance(p, KhaltiProvider)
    return p


def _init_response(pidx: str = "pidx1", expires_in_min: int = 30, clock=None) -> httpx.Response:
    expires = (clock() + timedelta(minutes=expires_in_min)).isoformat()
    return httpx.Response(200, json={"pidx": pidx,
                                     "payment_url": f"https://test-pay.khalti.com/?pidx={pidx}",
                                     "expires_at": expires, "expires_in": 1800})


@respx.mock
async def test_initiate_sends_paisa_and_auth(pc, clock) -> None:
    order = make_order(pc, PaymentMethod.KHALTI)
    route = respx.post(INIT).mock(return_value=_init_response(clock=clock))
    init = await _provider(pc).client.initiate(order)
    req = route.calls.last.request
    body = json.loads(req.content)
    assert req.headers["Authorization"] == "Key test_secret_key_123"
    assert body["amount"] == 54000
    assert body["purchase_order_id"] == order.order_ref
    assert body["purchase_order_name"] == f"Order {order.order_ref}"
    assert body["return_url"] == "http://localhost:8000/pay/khalti/return"
    assert body["website_url"] == "http://localhost:8000"
    assert body["customer_info"] == {"name": "Sita Sharma", "phone": "9800000001"}
    assert init.pidx == "pidx1" and init.payment_url.startswith("https://test-pay.khalti.com/")


@respx.mock
async def test_initiate_error_raises_payment_error(pc) -> None:
    order = make_order(pc, PaymentMethod.KHALTI)
    respx.post(INIT).mock(return_value=httpx.Response(401, json={"detail": "Invalid token."}))
    with pytest.raises(PaymentError):
        await _provider(pc).client.initiate(order)
    respx.post(INIT).mock(return_value=httpx.Response(200, json={"nope": 1}))
    with pytest.raises(PaymentError):
        await _provider(pc).client.initiate(order)
    respx.post(INIT).mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(PaymentError):
        await _provider(pc).client.initiate(order)


@pytest.mark.parametrize("http,status,ours", [
    (200, "Completed", "completed"), (200, "Pending", "pending"), (200, "Initiated", "pending"),
    (200, "Refunded", "failed"), (200, "Partially Refunded", "failed"),
    (400, "Expired", "expired"), (400, "User canceled", "cancelled"),
])
@respx.mock
async def test_lookup_mapping(pc, http: int, status: str, ours: str) -> None:
    respx.post(LOOKUP).mock(return_value=httpx.Response(http, json={
        "pidx": "pidx1", "total_amount": 54000, "status": status,
        "transaction_id": "T1" if status == "Completed" else None, "fee": 0,
        "refunded": False}))
    check = await _provider(pc).client.lookup("pidx1")
    assert check.status == ours
    assert check.amount == 540
    assert check.provider_txn_id == ("T1" if status == "Completed" else None)


@respx.mock
async def test_lookup_errors_are_unknown(pc) -> None:
    client = _provider(pc).client
    respx.post(LOOKUP).mock(return_value=httpx.Response(500, text="oops"))
    assert (await client.lookup("pidx1")).status == "unknown"
    respx.post(LOOKUP).mock(return_value=httpx.Response(404, json={"detail": "Not found."}))
    assert (await client.lookup("pidx1")).status == "unknown"
    respx.post(LOOKUP).mock(side_effect=httpx.ReadTimeout("slow"))
    assert (await client.lookup("pidx1")).status == "unknown"
    respx.post(LOOKUP).mock(return_value=httpx.Response(200, json={
        "pidx": "other", "status": "Completed", "total_amount": 54000}))
    assert (await client.lookup("pidx1")).status == "unknown"


def test_paisa_to_npr() -> None:
    assert paisa_to_npr(54000) == 540
    assert paisa_to_npr("54000") == 540
    assert paisa_to_npr(54050) is None
    assert paisa_to_npr(None) is None
    assert paisa_to_npr("junk") is None


@respx.mock
async def test_open_session_reuses_unexpired_pidx(pc, clock) -> None:
    order = make_order(pc, PaymentMethod.KHALTI)
    route = respx.post(INIT).mock(return_value=_init_response(clock=clock))
    provider = _provider(pc)
    url1 = await provider.open_session(order)
    url2 = await provider.open_session(order)
    assert url1 == url2
    assert route.call_count == 1
    rows = store.for_order(pc.session_factory, order.id)
    assert [(r.provider, r.provider_ref, r.amount, r.status) for r in rows] == [
        ("khalti", "pidx1", 540, "initiated")]
    # near expiry -> a new session
    clock.advance(minutes=29)
    route.mock(return_value=_init_response("pidx2", clock=clock))
    assert (await provider.open_session(order)).endswith("pidx2")
    assert route.call_count == 2


async def test_start_is_lazy_and_needs_key(pc, make_container) -> None:
    order = make_order(pc, PaymentMethod.KHALTI)
    start = await pc.payments.start(order)
    assert start.messages[0].url_button.url.startswith(
        f"http://localhost:8000/pay/khalti/start/{order.order_ref}?t=")
    assert store.for_order(pc.session_factory, order.id) == []
    assert pc.orders.get(order.id).payment_status is PaymentStatus.UNPAID
    no_key = make_container()
    assert PaymentMethod.KHALTI not in no_key.payments.available_methods()


async def test_khalti_below_minimum_amount(pc) -> None:
    from dataclasses import replace

    order = replace(make_order(pc, PaymentMethod.KHALTI), total=9)
    with pytest.raises(PaymentError):
        await _provider(pc).client.initiate(order)
