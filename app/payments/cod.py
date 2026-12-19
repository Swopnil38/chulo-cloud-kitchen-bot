"""Cash on Delivery: the order is confirmed (and sent to the kitchen) right away."""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.contracts import OrderView, OutgoingMessage, PaymentMethod, PaymentStart
from app.core import text
from app.payments.base import PaymentProvider

if TYPE_CHECKING:
    from app.core.orders import OrderService


class CodProvider(PaymentProvider):
    method = PaymentMethod.COD

    def __init__(self, orders: OrderService) -> None:
        self.orders = orders

    async def start(self, order: OrderView) -> PaymentStart:
        view = await self.orders.confirm_cod(order.id)
        msg = OutgoingMessage(text=text.clip(
            f"{text.order_summary(view)}\n\n"
            f"Please pay {text.money(view.total)} on delivery. Dhanyabad!", 1000))
        return PaymentStart(messages=[msg], confirmed_now=True)
