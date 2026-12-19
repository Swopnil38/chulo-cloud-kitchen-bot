"""Fixtures for tests/kitchen: sample orders built without a database."""
from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.contracts import (
    Channel,
    OrderLine,
    OrderStatus,
    OrderView,
    PaymentMethod,
    PaymentStatus,
)

# 2026-12-19 06:00 UTC = 11:45 Kathmandu
T0 = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)


def sample_order(**changes: object) -> OrderView:
    base = OrderView(
        id=7, order_ref="CK-261219-007", channel=Channel.WHATSAPP,
        channel_user_id="9779800000001", customer_name="Sita Sharma", phone="9800000001",
        address="Baneshwor, near Everest Bank, Kathmandu", note="less spicy",
        lines=(OrderLine("MOMO-CHK-STEAM", "Chicken Steam Momo", 220, 2, 440),
               OrderLine("DRK-COKE", "Coke 500ml", 80, 1, 80)),
        subtotal=520, delivery_fee=100, total=620,
        payment_method=PaymentMethod.ESEWA, payment_status=PaymentStatus.PAID,
        status=OrderStatus.CONFIRMED, created_at=T0, confirmed_at=T0,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


@pytest.fixture
def order() -> OrderView:
    return sample_order()
