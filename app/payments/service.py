"""Payment service: provider registry, verified payment events and the factory."""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

import httpx
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import OrderStatus, OrderView, PaymentMethod, PaymentService, PaymentStart
from app.core.clock import utcnow
from app.core.orders import OrderService
from app.db.models import Payment
from app.payments import store
from app.payments.base import PaymentProvider, ProviderCheck
from app.payments.cod import CodProvider
from app.payments.esewa import EsewaClient, EsewaProvider
from app.payments.fonepay import FonepayProvider
from app.payments.khalti import KhaltiClient, KhaltiProvider

log = logging.getLogger(__name__)

AMOUNT_MISMATCH_ALERT = "AMOUNT MISMATCH - check payment"

# what a provider check means for the payments row
_ROW_STATUS = {"completed": "completed", "pending": "pending", "failed": "failed",
               "expired": "expired", "cancelled": "cancelled"}


class PaymentServiceImpl:
    """Implements PaymentService."""

    def __init__(self, settings: Settings, orders: OrderService, session_factory: sessionmaker,
                 providers: dict[PaymentMethod, PaymentProvider],
                 clock: Callable[[], datetime] = utcnow) -> None:
        self.settings = settings
        self.orders = orders
        self.session_factory = session_factory
        self.providers = providers
        self.clock = clock

    # ------------------------------------------------------------------ PaymentService

    def available_methods(self) -> list[PaymentMethod]:
        """Methods in settings order that have a provider with its keys configured."""
        return [m for m in self.settings.enabled_payment_methods()
                if m in self.providers and self.providers[m].configured()]

    def provider(self, method: PaymentMethod) -> PaymentProvider:
        return self.providers[method]

    async def start(self, order: OrderView) -> PaymentStart:
        if order.payment_method not in self.available_methods():
            raise ValueError(f"payment method {order.payment_method} is not available")
        return await self.provider(order.payment_method).start(order)

    async def reconcile(self) -> None:
        from app.payments import reconcile

        await reconcile.run(self, self.clock())

    # ------------------------------------------------------------------ verified events

    async def apply_check(self, payment: Payment, check: ProviderCheck, *,
                          notify: bool = True) -> OrderView | None:
        """Single path for every provider answer (return URL, failure URL, poller).

        completed + amount == DB order total -> mark_paid(payment_ref=provider_ref)
        completed + other amount             -> payment failed, staff alert
        failed / cancelled / expired         -> mark_payment_failed once per payment
        pending / unknown                    -> row stays open (pending), nothing else
        """
        now = self.clock()
        order = self.orders.get(payment.order_id)
        if order is None:
            log.error("payment %s points at a missing order", payment.provider_ref)
            return None
        current = store.get(self.session_factory, payment.id)
        if current is not None:
            payment = current
        raw = {**store.load_raw(payment), **check.raw}
        method = PaymentMethod(payment.provider)
        if payment.status == "completed" and check.status != "completed":
            return order  # never downgrade a verified payment

        if check.status == "completed":
            if check.amount != order.total:
                log.error("order %s: %s payment %s amount %r != order total %d",
                          order.order_ref, method, payment.provider_ref, check.amount,
                          order.total)
                old, _ = store.update(self.session_factory, payment.id, status="failed",
                                      provider_txn_id=check.provider_txn_id, raw=raw,
                                      verified_at=now)
                store.set_order_alert(self.session_factory, order.id, AMOUNT_MISMATCH_ALERT, now)
                if (old not in ("failed", "expired", "cancelled", "completed")
                        and self._is_current_method(order, method)):
                    return await self.orders.mark_payment_failed(
                        order.id, payment_ref=payment.provider_ref,
                        reason="amount did not match", notify=True)
                return self.orders.get(order.id)
            store.update(self.session_factory, payment.id, status="completed",
                         provider_txn_id=check.provider_txn_id, raw=raw, verified_at=now)
            return await self.orders.mark_paid(order.id, method=method,
                                               payment_ref=payment.provider_ref)

        if check.status in ("failed", "cancelled", "expired"):
            old, _ = store.update(self.session_factory, payment.id,
                                  status=_ROW_STATUS[check.status],
                                  provider_txn_id=check.provider_txn_id, raw=raw)
            if old in ("failed", "expired", "cancelled"):
                return order  # already handled once
            if not self._is_current_method(order, method):
                return self.orders.get(order.id)  # attempt of a method the customer left
            return await self.orders.mark_payment_failed(
                order.id, payment_ref=payment.provider_ref,
                reason=f"{method.value} payment {check.status}", notify=notify)

        # pending / unknown: keep polling
        if payment.status in ("initiated", "pending"):
            store.update(self.session_factory, payment.id,
                         status="pending" if check.status == "pending" else payment.status,
                         provider_txn_id=check.provider_txn_id, raw=raw)
        return order

    @staticmethod
    def _is_current_method(order: OrderView, method: PaymentMethod) -> bool:
        """A failed attempt only fails the order while the order still uses that method.

        Fonepay reuses its first payments row, so after Fonepay -> eSewa -> Fonepay the
        abandoned eSewa attempt is the newest row and the latest-row guard alone would let
        its expiry fail a Fonepay order the customer has already paid and claimed.
        """
        return order.payment_method is method

    async def check_payment(self, payment: Payment) -> ProviderCheck | None:
        provider = self.providers.get(PaymentMethod(payment.provider))
        if provider is None:
            return None
        return await provider.check(payment)

    async def staff_confirm(self, order_id: int) -> OrderView:
        """Kitchen button: Fonepay payment seen in the merchant app."""
        view = await self.orders.mark_paid(order_id, method=PaymentMethod.FONEPAY,
                                           payment_ref="staff")
        self._close_fonepay_row(view, "completed")
        return view

    async def staff_reject(self, order_id: int) -> OrderView:
        view = await self.orders.mark_payment_failed(order_id, reason="Payment not found")
        if view.status is OrderStatus.AWAITING_PAYMENT:
            self._close_fonepay_row(view, "failed")
        return view

    def _close_fonepay_row(self, view: OrderView, status: str) -> None:
        row = store.get_by_ref(self.session_factory, "fonepay", view.order_ref)
        if row is not None and row.status != "completed":
            store.update(self.session_factory, row.id, status=status,
                         provider_txn_id="staff" if status == "completed" else None,
                         verified_at=self.clock() if status == "completed" else None)


def build_providers(settings: Settings, http: httpx.AsyncClient, orders: OrderService,
                    session_factory: sessionmaker) -> dict[PaymentMethod, PaymentProvider]:
    return {
        PaymentMethod.COD: CodProvider(orders),
        PaymentMethod.ESEWA: EsewaProvider(settings, EsewaClient(settings, http),
                                           session_factory),
        PaymentMethod.KHALTI: KhaltiProvider(settings, KhaltiClient(settings, http),
                                             session_factory),
        PaymentMethod.FONEPAY: FonepayProvider(settings, orders, session_factory),
    }


def build_payment_service(settings: Settings, http: httpx.AsyncClient,
                          orders: OrderService, session_factory: sessionmaker) -> PaymentService:
    return PaymentServiceImpl(settings, orders, session_factory,
                              build_providers(settings, http, orders, session_factory))
