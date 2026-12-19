"""Public /pay routes: link tokens, eSewa success/failure, Khalti start/return, Fonepay QR."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.contracts import OrderStatus, PaymentMethod, PaymentStatus
from app.main import create_app
from app.payments import store
from app.payments.base import link_token
from tests.payments.conftest import (
    ESEWA_STATUS,
    KHALTI_BASE,
    encode,
    esewa_callback,
    make_order,
)

LOOKUP = KHALTI_BASE + "epayment/lookup/"
INIT = KHALTI_BASE + "epayment/initiate/"


@pytest.fixture
def pcont(make_container):
    return make_container(khalti_secret_key="test_secret_key_123")


@pytest.fixture
def mock() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        router.route(host="testserver").pass_through()
        yield router


@pytest.fixture
def web(pcont, mock) -> Iterator[TestClient]:
    with TestClient(create_app(pcont), follow_redirects=False) as c:
        yield c


def _tok(ref: str) -> str:
    return link_token("test", ref)


def _start_esewa(web, pcont, order) -> str:
    r = web.get(f"/pay/esewa/start/{order.order_ref}", params={"t": _tok(order.order_ref)})
    assert r.status_code == 200
    return f"{order.order_ref}-{len(store.for_order(pcont.session_factory, order.id))}"


def _status_ok(mock, total="540.0", status="COMPLETE"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "product_code": "EPAYTEST", "transaction_uuid": request.url.params["transaction_uuid"],
            "total_amount": total, "status": status, "ref_id": "0007VEA"})
    return mock.get(ESEWA_STATUS).mock(side_effect=handler)


# ---------------------------------------------------------------- eSewa start

def test_esewa_start_renders_signed_auto_form(web, pcont) -> None:
    order = make_order(pcont)
    r = web.get(f"/pay/esewa/start/{order.order_ref}", params={"t": _tok(order.order_ref)})
    assert r.status_code == 200
    html = r.text
    assert 'action="https://rc-epay.esewa.com.np/api/epay/main/v2/form"' in html
    assert f'name="transaction_uuid" value="{order.order_ref}-1"' in html
    assert 'name="total_amount" value="540"' in html
    assert ".submit()" in html and "Continue to eSewa" in html
    assert r.headers["cache-control"] == "no-store"
    assert pcont.orders.get(order.id).payment_status is PaymentStatus.PENDING
    [row] = store.for_order(pcont.session_factory, order.id)
    assert (row.provider, row.status, row.amount) == ("esewa", "initiated", 540)


@pytest.mark.parametrize("token", [None, "", "0000000000000000", "x"])
def test_esewa_start_bad_token_403(web, pcont, token) -> None:
    order = make_order(pcont)
    params = {"t": token} if token is not None else {}
    r = web.get(f"/pay/esewa/start/{order.order_ref}", params=params)
    assert r.status_code == 403
    assert store.for_order(pcont.session_factory, order.id) == []


def test_esewa_start_wrong_states(web, pcont) -> None:
    r = web.get("/pay/esewa/start/CK-999999-001", params={"t": _tok("CK-999999-001")})
    assert r.status_code == 404
    khalti_order = make_order(pcont, PaymentMethod.KHALTI)
    r = web.get(f"/pay/esewa/start/{khalti_order.order_ref}",
                params={"t": _tok(khalti_order.order_ref)})
    assert "Link replaced" in r.text
    cod = make_order(pcont, PaymentMethod.COD, user="9779800000002")
    import asyncio

    asyncio.run(pcont.orders.confirm_cod(cod.id))
    r = web.get(f"/pay/esewa/start/{cod.order_ref}", params={"t": _tok(cod.order_ref)})
    assert "no longer waiting" in r.text


# ---------------------------------------------------------------- eSewa success

def test_esewa_success_marks_paid_with_db_total(web, pcont, mock) -> None:
    order = make_order(pcont)
    uuid = _start_esewa(web, pcont, order)
    route = _status_ok(mock)
    # the callback claims a different amount: we must ask eSewa with OUR total
    data = encode(esewa_callback(uuid, total="1.0"))
    r = web.get("/pay/esewa/success", params={"data": data})
    assert r.status_code == 200 and "Payment received" in r.text
    assert route.calls.last.request.url.params["total_amount"] == "540"
    view = pcont.orders.get(order.id)
    assert view.payment_status is PaymentStatus.PAID and view.paid_ref == uuid
    assert view.status is OrderStatus.CONFIRMED
    # a second (replayed) success call changes nothing
    r = web.get("/pay/esewa/success", params={"data": data})
    assert "Payment received" in r.text
    assert len(pcont.sink.confirmed) == 1
    assert pcont.orders.get(order.id).payment_alert is None


def test_esewa_success_tampered_signature_changes_nothing(web, pcont, mock) -> None:
    order = make_order(pcont)
    uuid = _start_esewa(web, pcont, order)
    route = _status_ok(mock)
    data = esewa_callback(uuid)
    data["status"] = "COMPLETE "
    r = web.get("/pay/esewa/success", params={"data": encode(data)})
    assert r.status_code == 400
    assert route.call_count == 0
    assert pcont.orders.get(order.id).payment_status is PaymentStatus.PENDING
    r = web.get("/pay/esewa/success", params={"data": "not-base64!!"})
    assert r.status_code == 400


def test_esewa_success_unknown_uuid_and_wrong_product(web, pcont, mock) -> None:
    order = make_order(pcont)
    uuid = _start_esewa(web, pcont, order)
    route = _status_ok(mock)
    r = web.get("/pay/esewa/success", params={"data": encode(esewa_callback("CK-000000-000-1"))})
    assert r.status_code == 404
    other = esewa_callback(uuid, product_code="OTHERSHOP")
    r = web.get("/pay/esewa/success", params={"data": encode(other)})
    assert r.status_code == 400
    assert route.call_count == 0
    assert pcont.orders.get(order.id).payment_status is PaymentStatus.PENDING


def test_esewa_success_amount_mismatch_or_pending_not_paid(web, pcont, mock) -> None:
    order = make_order(pcont)
    uuid = _start_esewa(web, pcont, order)
    _status_ok(mock, status="PENDING")
    r = web.get("/pay/esewa/success", params={"data": encode(esewa_callback(uuid))})
    assert "Confirming your payment" in r.text
    assert pcont.orders.get(order.id).payment_status is PaymentStatus.PENDING
    _status_ok(mock, total="5.0")
    r = web.get("/pay/esewa/success", params={"data": encode(esewa_callback(uuid))})
    assert "not completed" in r.text
    view = pcont.orders.get(order.id)
    assert view.payment_status is PaymentStatus.FAILED and view.payment_alert


# ---------------------------------------------------------------- eSewa failure

@pytest.mark.parametrize("token", [None, "bad"])
def test_esewa_failure_without_valid_token_changes_nothing(web, pcont, mock, token) -> None:
    order = make_order(pcont)
    uuid = _start_esewa(web, pcont, order)
    route = _status_ok(mock, status="NOT_FOUND")
    params = {"u": uuid} | ({"t": token} if token else {})
    r = web.get("/pay/esewa/failure", params=params)
    assert r.status_code == 200 and "could not confirm your payment yet" in r.text
    assert route.call_count == 0
    assert pcont.orders.get(order.id).payment_status is PaymentStatus.PENDING
    assert store.get_by_ref(pcont.session_factory, "esewa", uuid).status == "initiated"
    r = web.get("/pay/esewa/failure", params={"u": "nope", "t": _tok(order.order_ref)})
    assert r.status_code == 200


def test_esewa_failure_with_token_cancels_attempt(web, pcont, mock) -> None:
    order = make_order(pcont)
    uuid = _start_esewa(web, pcont, order)
    _status_ok(mock, status="NOT_FOUND")
    r = web.get("/pay/esewa/failure", params={"u": uuid, "t": _tok(order.order_ref)})
    assert "Payment cancelled" in r.text
    assert pcont.orders.get(order.id).payment_status is PaymentStatus.FAILED
    assert store.get_by_ref(pcont.session_factory, "esewa", uuid).status == "cancelled"


def test_esewa_failure_but_actually_paid(web, pcont, mock) -> None:
    order = make_order(pcont)
    uuid = _start_esewa(web, pcont, order)
    _status_ok(mock)
    r = web.get("/pay/esewa/failure", params={"u": uuid, "t": _tok(order.order_ref)})
    assert "Payment received" in r.text
    assert pcont.orders.get(order.id).payment_status is PaymentStatus.PAID


@pytest.mark.parametrize("reply", ["timeout", "http500"])
def test_esewa_failure_keeps_attempt_open_when_status_is_unreachable(web, pcont, mock,
                                                                     reply) -> None:
    # eSewa may redirect to failure_url after a gateway timeout although the debit went
    # through: without a definite answer the attempt must stay open for reconcile
    order = make_order(pcont)
    uuid = _start_esewa(web, pcont, order)
    if reply == "timeout":
        mock.get(ESEWA_STATUS).mock(side_effect=httpx.ConnectTimeout("slow"))
    else:
        mock.get(ESEWA_STATUS).mock(return_value=httpx.Response(500, text="oops"))
    r = web.get("/pay/esewa/failure", params={"u": uuid, "t": _tok(order.order_ref)})
    assert r.status_code == 200 and "could not confirm your payment yet" in r.text
    assert pcont.orders.get(order.id).payment_status is PaymentStatus.PENDING
    assert store.get_by_ref(pcont.session_factory, "esewa", uuid).status in ("initiated",
                                                                            "pending")


# ---------------------------------------------------------------- Khalti

def _khalti_init(mock, pidx="pidx1"):
    return mock.post(INIT).mock(return_value=httpx.Response(200, json={
        "pidx": pidx, "payment_url": f"https://test-pay.khalti.com/?pidx={pidx}",
        "expires_at": "2099-01-01T00:00:00+05:45", "expires_in": 1800}))


def test_khalti_start_redirects_and_reuses(web, pcont, mock) -> None:
    order = make_order(pcont, PaymentMethod.KHALTI)
    route = _khalti_init(mock)
    for _ in range(2):
        r = web.get(f"/pay/khalti/start/{order.order_ref}", params={"t": _tok(order.order_ref)})
        assert r.status_code == 302
        assert r.headers["location"] == "https://test-pay.khalti.com/?pidx=pidx1"
    assert route.call_count == 1
    assert pcont.orders.get(order.id).payment_status is PaymentStatus.PENDING
    r = web.get(f"/pay/khalti/start/{order.order_ref}", params={"t": "bad"})
    assert r.status_code == 403


def test_khalti_start_provider_error(web, pcont, mock) -> None:
    order = make_order(pcont, PaymentMethod.KHALTI)
    mock.post(INIT).mock(return_value=httpx.Response(400, json={"amount": ["too small"]}))
    r = web.get(f"/pay/khalti/start/{order.order_ref}", params={"t": _tok(order.order_ref)})
    assert r.status_code == 502 and "could not open Khalti" in r.text


@pytest.mark.parametrize("http,status,expect_text,expect_pay", [
    (200, "Completed", "Payment received", PaymentStatus.PAID),
    (400, "User canceled", "cancelled or expired", PaymentStatus.FAILED),
    (400, "Expired", "cancelled or expired", PaymentStatus.FAILED),
    (200, "Pending", "Confirming your payment", PaymentStatus.PENDING),
])
def test_khalti_return_uses_lookup(web, pcont, mock, http, status, expect_text,
                                   expect_pay) -> None:
    order = make_order(pcont, PaymentMethod.KHALTI)
    _khalti_init(mock)
    web.get(f"/pay/khalti/start/{order.order_ref}", params={"t": _tok(order.order_ref)})
    mock.post(LOOKUP).mock(return_value=httpx.Response(http, json={
        "pidx": "pidx1", "total_amount": 54000, "status": status,
        "transaction_id": "TX1" if status == "Completed" else None, "fee": 0,
        "refunded": False}))
    # spoofed query values are ignored
    r = web.get("/pay/khalti/return", params={"pidx": "pidx1", "status": "Completed",
                                              "amount": "54000", "transaction_id": "fake"})
    assert expect_text in r.text
    assert pcont.orders.get(order.id).payment_status is expect_pay


def test_khalti_return_wrong_amount_and_unknown_pidx(web, pcont, mock) -> None:
    order = make_order(pcont, PaymentMethod.KHALTI)
    _khalti_init(mock)
    web.get(f"/pay/khalti/start/{order.order_ref}", params={"t": _tok(order.order_ref)})
    mock.post(LOOKUP).mock(return_value=httpx.Response(200, json={
        "pidx": "pidx1", "total_amount": 1000, "status": "Completed", "transaction_id": "T"}))
    web.get("/pay/khalti/return", params={"pidx": "pidx1"})
    assert pcont.orders.get(order.id).payment_status is not PaymentStatus.PAID
    assert web.get("/pay/khalti/return", params={"pidx": "zzz"}).status_code == 404
    assert web.get("/pay/khalti/return").status_code == 404


# ---------------------------------------------------------------- Fonepay QR + tunnel

def test_fonepay_qr(web, pcont, settings) -> None:
    Path(settings.fonepay_qr_image).unlink()
    assert web.get("/pay/fonepay/qr.png").status_code == 404
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    with open(settings.fonepay_qr_image, "wb") as fh:
        fh.write(png)
    r = web.get("/pay/fonepay/qr.png", headers={"CF-Connecting-IP": "1.2.3.4"})
    assert r.status_code == 200 and r.content == png
    assert r.headers["content-type"] == "image/png"


def test_pay_routes_public_but_kitchen_hidden_through_tunnel(web, pcont) -> None:
    order = make_order(pcont)
    r = web.get(f"/pay/esewa/start/{order.order_ref}", params={"t": _tok(order.order_ref)},
                headers={"CF-Connecting-IP": "1.2.3.4"})
    assert r.status_code == 200
    r = web.get("/kitchen", auth=("kitchen", "test"), headers={"CF-Connecting-IP": "1.2.3.4"})
    assert r.status_code == 404


def test_pages_have_no_external_assets(web, pcont) -> None:
    order = make_order(pcont)
    for r in (web.get("/pay/esewa/start/CK-1", params={"t": "x"}),
              web.get(f"/pay/esewa/start/{order.order_ref}",
                      params={"t": _tok(order.order_ref)})):
        assert "<link" not in r.text and "<script src" not in r.text
        assert "cdn" not in r.text.lower()


@pytest.mark.parametrize("agent", [
    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
    "meta-externalagent/1.1",
    "WhatsApp/2.24.1.6 A",
])
def test_link_preview_fetch_opens_no_attempt(web, pcont, mock, agent) -> None:
    init = _khalti_init(mock)
    esewa = make_order(pcont)
    khalti = make_order(pcont, PaymentMethod.KHALTI, user="9779800000002")
    for order, method in ((esewa, "esewa"), (khalti, "khalti")):
        r = web.get(f"/pay/{method}/start/{order.order_ref}", params={"t": _tok(order.order_ref)},
                    headers={"User-Agent": agent})
        assert r.status_code == 200 and "Open this link on your phone" in r.text
        assert store.for_order(pcont.session_factory, order.id) == []
        assert pcont.orders.get(order.id).payment_status is PaymentStatus.UNPAID
    assert init.call_count == 0
    # the Instagram / Facebook in-app browser is a real customer
    r = web.get(f"/pay/esewa/start/{esewa.order_ref}", params={"t": _tok(esewa.order_ref)},
                headers={"User-Agent": "Mozilla/5.0 (iPhone) Instagram 312.0.0.32.112 FBAN/FBIOS"})
    assert "Continue to eSewa" in r.text
