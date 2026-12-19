"""Link tokens, amount helpers, COD and Fonepay providers, available methods."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from app.contracts import OrderStatus, PaymentMethod, PaymentStatus
from app.payments import store
from app.payments.base import (
    link_secret,
    link_token,
    parse_amount,
    pay_link,
    verify_link_token,
    whole_npr,
)
from tests.payments.conftest import make_order


def test_link_token_is_short_hex_and_verifies() -> None:
    tok = link_token("secret", "CK-261219-001")
    assert len(tok) == 16 and int(tok, 16) >= 0
    assert verify_link_token("secret", "CK-261219-001", tok)
    assert not verify_link_token("secret", "CK-261219-002", tok)
    assert not verify_link_token("other", "CK-261219-001", tok)
    assert not verify_link_token("secret", "CK-261219-001", None)
    assert not verify_link_token("secret", "CK-261219-001", "")


def test_pay_link_and_dev_secret(settings) -> None:
    url = pay_link(settings, PaymentMethod.ESEWA, "CK-261219-001")
    assert url == ("http://localhost:8000/pay/esewa/start/CK-261219-001?t="
                   + link_token("test", "CK-261219-001"))
    blank = settings.model_copy(update={"app_secret_key": "",
                                        "public_base_url": "https://bot.example.com.np/"})
    assert link_secret(blank)  # never empty
    assert pay_link(blank, PaymentMethod.KHALTI, "X").startswith(
        "https://bot.example.com.np/pay/khalti/start/X?t=")


def test_amount_helpers() -> None:
    assert parse_amount("640.0") == Decimal("640")
    assert whole_npr(Decimal("640.00")) == 640
    assert whole_npr(Decimal("640.5")) is None


def test_available_methods_follow_settings_and_keys(make_container) -> None:
    c = make_container(payment_methods="fonepay,cod,esewa,khalti,bogus")
    assert c.payments.available_methods() == [PaymentMethod.FONEPAY, PaymentMethod.COD,
                                              PaymentMethod.ESEWA]
    c = make_container(payment_methods="cod,khalti", khalti_secret_key="k")
    assert c.payments.available_methods() == [PaymentMethod.COD, PaymentMethod.KHALTI]
    c = make_container(esewa_secret_key="")
    assert PaymentMethod.ESEWA not in c.payments.available_methods()


async def test_start_rejects_unavailable_method(make_container) -> None:
    c = make_container(payment_methods="cod")
    order = make_order(c, PaymentMethod.ESEWA)
    with pytest.raises(ValueError):
        await c.payments.start(order)


async def test_cod_start_confirms_and_runs_sink(pc) -> None:
    order = make_order(pc, PaymentMethod.COD)
    start = await pc.payments.start(order)
    assert start.confirmed_now is True
    view = pc.orders.get(order.id)
    assert view.status is OrderStatus.CONFIRMED
    assert view.payment_status is PaymentStatus.COD_DUE
    assert "Please pay Rs 540 on delivery" in start.messages[0].text
    assert [o.order_ref for o in pc.sink.confirmed] == [order.order_ref]


async def test_fonepay_start_twice_keeps_one_row(pc) -> None:
    order = make_order(pc, PaymentMethod.FONEPAY)
    start = await pc.payments.start(order)
    await pc.payments.start(order)
    rows = store.for_order(pc.session_factory, order.id)
    assert [(r.provider, r.provider_ref, r.status, r.amount) for r in rows] == [
        ("fonepay", order.order_ref, "pending", 540)]
    assert pc.orders.get(order.id).payment_status is PaymentStatus.PENDING
    [msg] = start.messages
    assert msg.image_path == "/pay/fonepay/qr.png"
    assert [o.id for o in msg.options] == ["PAID:fonepay", "PAY:change"]
    assert msg.style == "buttons"
    assert order.order_ref in msg.text and "Rs 540" in msg.text


async def test_fonepay_staff_confirm_and_reject(pc) -> None:
    order = make_order(pc, PaymentMethod.FONEPAY)
    await pc.payments.start(order)
    view = await pc.payments.staff_confirm(order.id)
    assert view.payment_status is PaymentStatus.PAID and view.paid_ref == "staff"
    assert view.status is OrderStatus.CONFIRMED
    row = store.get_by_ref(pc.session_factory, "fonepay", order.order_ref)
    assert row.status == "completed" and row.verified_at is not None
    # second confirm is a no-op (same ref)
    again = await pc.payments.staff_confirm(order.id)
    assert again.payment_alert is None
    assert len(pc.sink.confirmed) == 1

    other = make_order(pc, PaymentMethod.FONEPAY, user="9779800000002")
    await pc.payments.start(other)
    pc.orders.set_payment_claimed(other.id)
    rejected = await pc.payments.staff_reject(other.id)
    assert rejected.payment_status is PaymentStatus.FAILED
    assert rejected.payment_claimed is False
    assert store.get_by_ref(pc.session_factory, "fonepay", other.order_ref).status == "failed"


def test_fonepay_hidden_until_the_qr_image_exists(make_container, settings) -> None:
    # a fresh install has no data/fonepay_qr.png: offering Fonepay would send a broken image
    qr = Path(settings.fonepay_qr_image)
    qr.unlink(missing_ok=True)
    c = make_container()
    assert PaymentMethod.FONEPAY not in c.payments.available_methods()
    qr.write_bytes(b"\x89PNG\r\n\x1a\n")
    assert PaymentMethod.FONEPAY in c.payments.available_methods()


def test_test_mode_wallets_are_never_offered_in_prod(make_container) -> None:
    # eSewa/Khalti test credentials are public: in prod a sandbox "payment" would confirm a
    # real order for free
    c = make_container(app_env="prod", khalti_secret_key="test_key")
    methods = c.payments.available_methods()
    assert PaymentMethod.ESEWA not in methods and PaymentMethod.KHALTI not in methods
    assert PaymentMethod.COD in methods
    c = make_container(app_env="prod", esewa_env="live", esewa_product_code="SHOP",
                       esewa_secret_key="live-secret", khalti_env="live",
                       khalti_secret_key="live_key")
    methods = c.payments.available_methods()
    assert PaymentMethod.ESEWA in methods and PaymentMethod.KHALTI in methods
