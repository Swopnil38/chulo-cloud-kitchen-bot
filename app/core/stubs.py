"""Working stand-ins for integration points, used in phase 0, tests and the CLI."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from app.contracts import (
    Channel,
    Intent,
    NLUContext,
    NLUResult,
    OrderView,
    OutgoingMessage,
    PaymentMethod,
    PaymentStart,
    SinkResult,
)

if TYPE_CHECKING:
    from app.core.menu import Menu
    from app.core.orders import OrderService

log = logging.getLogger(__name__)


class LoggingNotifier:
    """Notifier that logs messages and keeps them in `.sent` (tests, CLI)."""

    def __init__(self) -> None:
        self.sent: list[tuple[Channel, str, list[OutgoingMessage]]] = []

    async def send(self, channel: Channel, user_id: str,
                   messages: list[OutgoingMessage]) -> bool:
        self.sent.append((channel, user_id, list(messages)))
        for m in messages:
            log.info("notify %s:%s -> %s", channel, user_id, m.text[:200].replace("\n", " | "))
        return True


class NullSink:
    """OrderSink that does nothing (no Excel, no printer)."""

    def __init__(self) -> None:
        self.confirmed: list[OrderView] = []

    async def on_order_confirmed(self, order: OrderView) -> SinkResult:
        self.confirmed.append(order)
        return SinkResult(excel_ok=True, printed=False)

    async def reprint(self, order: OrderView) -> SinkResult:
        return SinkResult(excel_ok=True, printed=False)

    async def retry_excel(self, order: OrderView) -> bool:
        return True


class CodOnlyPaymentService:
    """PaymentService offering Cash on Delivery only."""

    def __init__(self, orders: OrderService) -> None:
        self.orders = orders

    def available_methods(self) -> list[PaymentMethod]:
        return [PaymentMethod.COD]

    async def start(self, order: OrderView) -> PaymentStart:
        from app.core import text

        view = await self.orders.confirm_cod(order.id)
        msg = OutgoingMessage(text=f"{text.order_summary(view)}\n\n"
                                   f"Please pay {text.money(view.total)} on delivery. Dhanyabad!")
        return PaymentStart(messages=[msg], confirmed_now=True)

    async def reconcile(self) -> None:
        return None


class StaticNLU:
    """NLU that returns UNKNOWN, or a scripted result keyed by lower-cased text."""

    def __init__(self, scripted: dict[str, NLUResult] | None = None) -> None:
        self.scripted = {k.strip().lower(): v for k, v in (scripted or {}).items()}
        self.calls: list[str] = []

    async def understand(self, text: str, ctx: NLUContext) -> NLUResult:
        self.calls.append(text)
        return self.scripted.get(text.strip().lower(), NLUResult(intent=Intent.UNKNOWN))

    def reload_menu(self, menu: Menu) -> None:
        return None
