"""Fonepay QR: static merchant QR, customer says "I have paid", staff confirm on the board."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import Option, OrderView, OutgoingMessage, PaymentMethod, PaymentStart
from app.core import text
from app.core.clock import utcnow
from app.payments import store
from app.payments.base import PaymentError, PaymentProvider

if TYPE_CHECKING:
    from app.core.orders import OrderService

__all__ = ["FonepayProvider", "PaymentError", "QR_PUBLIC_PATH", "STAFF_REF"]

QR_PUBLIC_PATH = "/pay/fonepay/qr.png"
STAFF_REF = "staff"


class FonepayProvider(PaymentProvider):
    method = PaymentMethod.FONEPAY

    def __init__(self, settings: Settings, orders: OrderService, session_factory: sessionmaker,
                 clock: Callable[[], datetime] = utcnow) -> None:
        self.settings = settings
        self.orders = orders
        self.session_factory = session_factory
        self.clock = clock

    def configured(self) -> bool:
        """Offered only once the kitchen's QR image is in place (FONEPAY_QR_IMAGE)."""
        return Path(self.settings.fonepay_qr_image).is_file()

    async def start(self, order: OrderView) -> PaymentStart:
        # get-or-create: the customer may come back to Fonepay after switching method
        payment, created = store.get_or_create(
            self.session_factory, order=order, provider="fonepay",
            provider_ref=order.order_ref, status="pending", now=self.clock())
        if not created and payment.status != "pending":
            store.update(self.session_factory, payment.id, status="pending")
        self.orders.set_payment_pending(order.id)
        msg = OutgoingMessage(
            text=(f"Scan this Fonepay QR, pay {text.money(order.total)}, write "
                  f"*{order.order_ref}* in remarks, then tap *I have paid*."),
            image_path=QR_PUBLIC_PATH,
            options=[Option("PAID:fonepay", "I have paid"), Option("PAY:change", "Other method")],
            style="buttons",
        )
        return PaymentStart(messages=[msg], confirmed_now=False)
