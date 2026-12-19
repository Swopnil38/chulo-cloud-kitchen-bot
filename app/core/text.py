"""All customer-facing copy, so tone stays consistent and testable."""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.contracts import Option, OrderView, PaymentMethod

if TYPE_CHECKING:
    from app.config import Settings
    from app.core.cart import PricedCart


def greeting(kitchen_name: str, customer_name: str | None) -> str:
    raise NotImplementedError


def order_summary(order: OrderView) -> str:
    raise NotImplementedError


def cart_summary(priced: PricedCart) -> str:
    raise NotImplementedError


def payment_options(methods: list[PaymentMethod]) -> list[Option]:
    raise NotImplementedError


def status_update(order: OrderView) -> str:
    raise NotImplementedError


def payment_received(order: OrderView) -> str:
    raise NotImplementedError


def payment_failed(order: OrderView, reason: str | None) -> str:
    raise NotImplementedError


def closed_now(settings: Settings) -> str:
    raise NotImplementedError


def generic_error() -> str:
    return "Sorry, something went wrong. Type *menu* to start again."


def handoff(kitchen_phone: str | None) -> str:
    raise NotImplementedError


def handoff_cancel(order: OrderView, kitchen_phone: str | None) -> str:
    raise NotImplementedError


def order_expired(order: OrderView) -> str:
    raise NotImplementedError
