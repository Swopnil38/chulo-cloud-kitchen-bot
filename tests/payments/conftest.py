"""Fixtures for tests/payments: real payment service, order helpers, fixed clock."""
from __future__ import annotations

import base64
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.container import Container
from app.contracts import Channel, OrderView, PaymentMethod
from app.core.cart import Cart
from app.payments.esewa import EsewaClient
from app.payments.service import PaymentServiceImpl

USER = "9779800000001"
ESEWA_STATUS = "https://uat.esewa.com.np/api/epay/transaction/status/"
KHALTI_BASE = "https://dev.khalti.com/api/v2/"
TEST_SECRET = "8gBm/:&EnhH.1/q("
T0 = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)


class FixedClock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


def make_order(c: Container, method: PaymentMethod = PaymentMethod.ESEWA,
               lines: tuple[tuple[str, int], ...] = (("MOMO-CHK-STEAM", 2),),
               user: str = USER) -> OrderView:
    """2 x Chicken Steam Momo = 440 + 100 delivery = Rs 540."""
    cart = Cart()
    for code, qty in lines:
        cart.add(code, qty)
    return c.orders.create_order(channel=Channel.WHATSAPP, user_id=user, cart=cart,
                                 name="Sita Sharma", phone="9800000001",
                                 address="Baneshwor, near Everest Bank", note=None,
                                 method=method)


def esewa_callback(uuid: str, total: str = "540.0", *, status: str = "COMPLETE",
                   product_code: str = "EPAYTEST", secret: str = TEST_SECRET,
                   code: str = "000AWEO") -> dict[str, Any]:
    data: dict[str, Any] = {
        "transaction_code": code, "status": status, "total_amount": total,
        "transaction_uuid": uuid, "product_code": product_code,
        "signed_field_names": "transaction_code,status,total_amount,transaction_uuid,"
                              "product_code,signed_field_names",
    }
    msg = ",".join(f"{k}={data[k]}" for k in data["signed_field_names"].split(","))
    data["signature"] = EsewaClient.sign(secret, msg)
    return data


def encode(data: dict[str, Any]) -> str:
    return base64.b64encode(json.dumps(data).encode()).decode()


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture
def pc(make_container: Callable[..., Container], clock: FixedClock) -> Container:
    """Container with the real payment service, Khalti keys set and a fixed clock."""
    c = make_container(khalti_secret_key="test_secret_key_123")
    c.orders.clock = clock
    svc = c.payments
    assert isinstance(svc, PaymentServiceImpl)
    svc.clock = clock
    for provider in svc.providers.values():
        if hasattr(provider, "clock"):
            provider.clock = clock
        client = getattr(provider, "client", None)
        if client is not None and hasattr(client, "clock"):
            client.clock = clock
    return c


@pytest.fixture
def svc(pc: Container) -> PaymentServiceImpl:
    assert isinstance(pc.payments, PaymentServiceImpl)
    return pc.payments
