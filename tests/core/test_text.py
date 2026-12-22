"""Customer copy and plain-text rendering."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.config import Settings
from app.contracts import (
    Channel,
    OrderLine,
    OrderStatus,
    OrderView,
    OutgoingMessage,
    PaymentMethod,
    PaymentStatus,
    UrlButton,
)
from app.core import text
from app.core.render_text import render_plain


def _order(**kw) -> OrderView:
    base = dict(
        id=1, order_ref="CK-261219-007", channel=Channel.WHATSAPP,
        channel_user_id="9779800000001", customer_name="Sita Sharma", phone="9800000001",
        address="Baneshwor, near Everest Bank", note=None,
        lines=(OrderLine("MOMO-CHK-STEAM", "Chicken Steam Momo", 220, 2, 440),),
        subtotal=440, delivery_fee=100, total=540, payment_method=PaymentMethod.COD,
        payment_status=PaymentStatus.COD_DUE, status=OrderStatus.CONFIRMED,
        created_at=datetime(2026, 12, 19, tzinfo=UTC), confirmed_at=None,
    )
    base.update(kw)
    return OrderView(**base)


def test_money() -> None:
    assert text.money(640) == "Rs 640"
    assert text.money(1250) == "Rs 1,250"


def test_clip() -> None:
    assert text.clip("short", 10) == "short"
    clipped = text.clip("Chicken Thakali Set Deluxe", 20)
    assert len(clipped) == 20 and clipped.endswith("…")


def test_greeting() -> None:
    s = Settings(_env_file=None, kitchen_name="Chulo Kitchen", open_hours="10:00-21:30")
    hello = text.greeting(s, "Sita Sharma")
    assert hello.startswith("Namaste Sita 🙏") and "*Chulo Kitchen*" in hello
    assert "10:00 AM - 9:30 PM" in hello and "free above Rs 2,000" in hello
    assert text.greeting(s, None).startswith("Namaste 🙏")
    assert "closed right now" in text.greeting(s, None, open_now=False)


def test_order_summary() -> None:
    s = text.order_summary(_order(note="less spicy", total=1250, subtotal=1150))
    assert "CK-261219-007" in s
    assert "2 × Chicken Steam Momo — Rs 440" in s
    assert "Rs 1,250" in s
    assert "Baneshwor" in s and "less spicy" in s
    assert "Free" in text.order_summary(_order(delivery_fee=0))


def test_payment_options_titles() -> None:
    opts = text.payment_options(list(PaymentMethod))
    assert [o.title for o in opts] == ["Cash on Delivery", "eSewa", "Khalti", "Fonepay QR"]
    assert [o.id for o in opts] == ["PAY:cod", "PAY:esewa", "PAY:khalti", "PAY:fonepay"]
    assert all(len(o.title) <= 20 for o in opts)


@pytest.mark.parametrize("status", list(OrderStatus))
def test_status_update_every_status(status: OrderStatus) -> None:
    msg = text.status_update(_order(status=status))
    assert "CK-261219-007" in msg


def test_out_for_delivery_cod_mentions_cash() -> None:
    assert "Rs 540" in text.status_update(_order(status=OrderStatus.OUT_FOR_DELIVERY))
    paid = _order(status=OrderStatus.OUT_FOR_DELIVERY, payment_status=PaymentStatus.PAID)
    assert "Rs 540" not in text.status_update(paid)


def test_other_copy() -> None:
    o = _order()
    assert "Rs 540" in text.payment_received(o)
    assert "timeout" in text.payment_failed(o, "timeout")
    assert "9800000000" in text.handoff("9800000000")
    assert "staff" in text.handoff(None)
    assert "9800000000" in text.handoff_cancel(o, "9800000000")
    assert "already confirmed" in text.handoff_cancel(o, None)
    assert "not received" in text.order_expired(o)
    assert "menu" in text.generic_error()
    closed = text.closed_now(Settings(_env_file=None, open_hours="10:00-21:30"))
    assert "10:00 AM - 9:30 PM" in closed


def test_render_plain() -> None:
    from app.contracts import Option

    msg = OutgoingMessage(text="Pick one", header="Menu", footer="Thanks",
                          options=[Option("A", "Alpha", "first"), Option("B", "Beta")],
                          url_button=UrlButton("Pay", "https://x.test/p"),
                          image_path="/pay/fonepay/qr.png")
    out = render_plain(msg)
    assert out.splitlines() == ["Menu", "Pick one", "1. Alpha - first", "2. Beta",
                                "Pay: https://x.test/p", "[image: /pay/fonepay/qr.png]",
                                "Thanks"]
    assert "- Alpha" in render_plain(msg, numbered=False)
