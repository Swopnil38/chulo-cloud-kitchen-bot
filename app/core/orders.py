"""Order service: creation, confirmation (exactly once), payments and status (phase 0 skeleton)."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime

from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import (
    Channel,
    Notifier,
    OrderSink,
    OrderStatus,
    OrderView,
    PaymentMethod,
    SinkResult,
)
from app.core.cart import Cart
from app.core.clock import utcnow
from app.core.menu import Menu


class InvalidTransition(ValueError):
    pass


ALLOWED: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.AWAITING_PAYMENT: {OrderStatus.CONFIRMED, OrderStatus.CANCELLED},
    OrderStatus.CONFIRMED: {OrderStatus.PREPARING, OrderStatus.CANCELLED},
    OrderStatus.PREPARING: {OrderStatus.READY, OrderStatus.CANCELLED},
    OrderStatus.READY: {OrderStatus.OUT_FOR_DELIVERY, OrderStatus.DELIVERED,
                        OrderStatus.CANCELLED},
    OrderStatus.OUT_FOR_DELIVERY: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: set(),
    OrderStatus.CANCELLED: set(),
}


class OrderService:
    def __init__(self, *, settings: Settings, session_factory: sessionmaker, menu: Menu,
                 sink: OrderSink, notifier: Notifier,
                 clock: Callable[[], datetime] = utcnow) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.menu = menu
        self.sink = sink
        self.notifier = notifier
        self.clock = clock

    def create_order(self, *, channel: Channel, user_id: str, cart: Cart,
                     name: str, phone: str, address: str, note: str | None,
                     method: PaymentMethod, source_message_id: str | None = None) -> OrderView:
        raise NotImplementedError

    def reload_menu(self, menu: Menu) -> None:
        self.menu = menu

    def get(self, order_id: int) -> OrderView | None:
        raise NotImplementedError

    def get_by_ref(self, order_ref: str) -> OrderView | None:
        raise NotImplementedError

    def latest_for_user(self, channel: Channel, user_id: str) -> OrderView | None:
        raise NotImplementedError

    def list_board(self, local_day: date) -> list[OrderView]:
        raise NotImplementedError

    def today_stats(self) -> tuple[int, int]:
        raise NotImplementedError

    async def confirm_cod(self, order_id: int) -> OrderView:
        raise NotImplementedError

    async def _confirm(self, order_id: int) -> OrderView:
        raise NotImplementedError

    async def mark_paid(self, order_id: int, *, method: PaymentMethod,
                        payment_ref: str, notify: bool = True) -> OrderView:
        raise NotImplementedError

    async def mark_payment_failed(self, order_id: int, *, payment_ref: str | None = None,
                                  reason: str | None = None, notify: bool = True) -> OrderView:
        raise NotImplementedError

    def set_payment_pending(self, order_id: int) -> None:
        raise NotImplementedError

    def set_payment_claimed(self, order_id: int) -> None:
        raise NotImplementedError

    def clear_payment_alert(self, order_id: int) -> None:
        raise NotImplementedError

    def change_method(self, order_id: int, method: PaymentMethod) -> OrderView:
        raise NotImplementedError

    async def expire_unpaid(self, *, older_than_minutes: int) -> int:
        return 0

    async def set_status(self, order_id: int, status: OrderStatus,
                         *, notify: bool = True) -> OrderView:
        raise NotImplementedError

    async def cancel(self, order_id: int, *, reason: str | None = None,
                     notify: bool = True) -> OrderView:
        raise NotImplementedError

    async def reprint(self, order_id: int) -> SinkResult:
        raise NotImplementedError

    async def retry_pending_excel(self) -> int:
        return 0
