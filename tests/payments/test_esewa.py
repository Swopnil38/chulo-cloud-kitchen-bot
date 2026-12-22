"""eSewa ePay v2: signing, form fields, response verification and the status API."""
from __future__ import annotations

import base64
import json
from decimal import Decimal

import httpx
import pytest
import respx

from app.contracts import PaymentMethod
from app.payments.base import link_token
from app.payments.esewa import EsewaClient, EsewaProvider
from tests.payments.conftest import ESEWA_STATUS, TEST_SECRET, encode, esewa_callback, make_order


def _client(pc) -> EsewaClient:
    provider = pc.payments.provider(PaymentMethod.ESEWA)
    assert isinstance(provider, EsewaProvider)
    return provider.client


def test_signature_known_answer() -> None:
    msg = "total_amount=100,transaction_uuid=11-201-13,product_code=EPAYTEST"
    assert EsewaClient.sign(TEST_SECRET, msg) == "+jWFkfo8GeBSZ0iFw2O2QQ/hwHAjSPo7Tlbf/HWw50A="


def test_build_form_fields_and_signature(pc) -> None:
    order = make_order(pc)
    form = _client(pc).build_form(order, f"{order.order_ref}-1")
    assert form["amount"] == "440"
    assert form["product_delivery_charge"] == "100"
    assert form["tax_amount"] == "0" and form["product_service_charge"] == "0"
    assert form["total_amount"] == "540"
    assert form["product_code"] == "EPAYTEST"
    assert form["signed_field_names"] == "total_amount,transaction_uuid,product_code"
    assert form["success_url"] == "http://localhost:8000/pay/esewa/success"
    token = link_token("test", order.order_ref)
    assert form["failure_url"] == (f"http://localhost:8000/pay/esewa/failure?u="
                                   f"{order.order_ref}-1&t={token}")
    expected = EsewaClient.sign(
        TEST_SECRET, f"total_amount=540,transaction_uuid={order.order_ref}-1,product_code=EPAYTEST")
    assert form["signature"] == expected
    # amounts in the form add up
    assert int(form["amount"]) + int(form["product_delivery_charge"]) == int(form["total_amount"])


def test_decode_response_roundtrip_and_tolerances() -> None:
    data = esewa_callback("CK-1-1")
    raw = encode(data)
    assert EsewaClient.decode_response(raw) == data
    # '+' turned into ' ' by a sloppy query string, and missing padding
    assert EsewaClient.decode_response(raw.replace("+", " ").rstrip("=")) == data
    urlsafe = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
    assert EsewaClient.decode_response(urlsafe) == data


@pytest.mark.parametrize("junk", ["", "%%%", "bm90IGpzb24=", base64.b64encode(b"[1,2]").decode(),
                                  "A" * 9000])
def test_decode_response_rejects_junk(junk: str) -> None:
    with pytest.raises(ValueError):
        EsewaClient.decode_response(junk)


def test_verify_response_valid(pc) -> None:
    assert _client(pc).verify_response(esewa_callback("CK-1-1"))


@pytest.mark.parametrize("field,value", [
    ("total_amount", "1.0"), ("status", "PENDING"), ("transaction_uuid", "CK-1-2"),
    ("product_code", "OTHER"), ("transaction_code", "XYZ"),
])
def test_verify_response_rejects_tampering(pc, field: str, value: str) -> None:
    data = esewa_callback("CK-1-1")
    data[field] = value
    assert not _client(pc).verify_response(data)


def test_verify_response_rejects_wrong_secret_and_missing_fields(pc) -> None:
    client = _client(pc)
    assert not client.verify_response(esewa_callback("CK-1-1", secret="other"))
    data = esewa_callback("CK-1-1")
    del data["signature"]
    assert not client.verify_response(data)
    data = esewa_callback("CK-1-1")
    data["signed_field_names"] = "transaction_code"   # too few fields signed
    data["signature"] = EsewaClient.sign(TEST_SECRET, "transaction_code=000AWEO")
    assert not client.verify_response(data)
    data = esewa_callback("CK-1-1")
    data["total_amount"] = {"x": 1}
    assert not client.verify_response(data)


@pytest.mark.parametrize("raw,expected", [
    ("640.0", Decimal("640")), ("1,250", Decimal("1250")), (640, Decimal("640")),
    ("1,250.00", Decimal("1250")), (" 99.5 ", Decimal("99.5")),
])
def test_parse_amount(raw, expected) -> None:
    assert EsewaClient.parse_amount(raw) == expected


@pytest.mark.parametrize("raw", ["abc", "", "NaN", "Infinity", True])
def test_parse_amount_rejects_junk(raw) -> None:
    with pytest.raises(ValueError):
        EsewaClient.parse_amount(raw)


@pytest.mark.parametrize("esewa_status,ours", [
    ("COMPLETE", "completed"), ("PENDING", "pending"), ("AMBIGUOUS", "pending"),
    ("NOT_FOUND", "unknown"), ("CANCELED", "cancelled"), ("FULL_REFUND", "failed"),
    ("PARTIAL_REFUND", "failed"), ("WEIRD", "unknown"),
])
@respx.mock
async def test_status_mapping(pc, esewa_status: str, ours: str) -> None:
    respx.get(ESEWA_STATUS).mock(return_value=httpx.Response(200, json={
        "product_code": "EPAYTEST", "transaction_uuid": "CK-1-1", "total_amount": 540.0,
        "status": esewa_status, "ref_id": "0001TS9" if esewa_status == "COMPLETE" else None}))
    check = await _client(pc).status("CK-1-1", 540)
    assert check.status == ours
    assert check.amount == 540


@respx.mock
async def test_status_sends_db_total_and_parses_decimal(pc) -> None:
    route = respx.get(ESEWA_STATUS).mock(return_value=httpx.Response(200, json={
        "transaction_uuid": "CK-1-1", "total_amount": "1,250.0", "status": "COMPLETE",
        "ref_id": "R1"}))
    check = await _client(pc).status("CK-1-1", 1250)
    params = route.calls.last.request.url.params
    assert params["total_amount"] == "1250"
    assert params["product_code"] == "EPAYTEST"
    assert params["transaction_uuid"] == "CK-1-1"
    assert (check.status, check.amount, check.provider_txn_id) == ("completed", 1250, "R1")


@respx.mock
async def test_status_fractional_amount_is_not_whole_rupees(pc) -> None:
    respx.get(ESEWA_STATUS).mock(return_value=httpx.Response(200, json={
        "transaction_uuid": "CK-1-1", "total_amount": "539.5", "status": "COMPLETE"}))
    check = await _client(pc).status("CK-1-1", 540)
    assert check.amount is None


@respx.mock
async def test_status_errors_are_unknown(pc) -> None:
    client = _client(pc)
    respx.get(ESEWA_STATUS).mock(return_value=httpx.Response(503, text="down"))
    assert (await client.status("CK-1-1", 540)).status == "unknown"
    respx.get(ESEWA_STATUS).mock(side_effect=httpx.ConnectTimeout("slow"))
    assert (await client.status("CK-1-1", 540)).status == "unknown"
    respx.get(ESEWA_STATUS).mock(return_value=httpx.Response(200, json={
        "transaction_uuid": "OTHER", "status": "COMPLETE", "total_amount": 540}))
    assert (await client.status("CK-1-1", 540)).status == "unknown"


async def test_start_message_has_pay_link_and_no_options(pc) -> None:
    order = make_order(pc)
    start = await pc.payments.start(order)
    assert start.confirmed_now is False
    [msg] = start.messages
    assert msg.options == []
    assert msg.url_button is not None and msg.url_button.title == "Pay with eSewa"
    token = link_token("test", order.order_ref)
    assert msg.url_button.url == (f"http://localhost:8000/pay/esewa/start/{order.order_ref}"
                                  f"?t={token}")
    assert "Rs 540" in msg.text and "change" in (msg.footer or "")
    assert len(msg.text) <= 1000


def test_new_attempt_numbers_uuids(pc) -> None:
    order = make_order(pc)
    provider = pc.payments.provider(PaymentMethod.ESEWA)
    a1 = provider.new_attempt(order)
    a2 = provider.new_attempt(order)
    assert (a1.provider_ref, a2.provider_ref) == (f"{order.order_ref}-1", f"{order.order_ref}-2")
    assert a1.amount == 540 and a1.status == "initiated"
