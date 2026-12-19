"""Periodic payment reconciliation, attempt expiry and unpaid-order timeout."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from app.contracts import PaymentStatus
from app.payments import store
from app.payments.base import ProviderCheck

if TYPE_CHECKING:
    from app.db.models import Payment
    from app.payments.service import PaymentServiceImpl

log = logging.getLogger(__name__)

RECHECK_WINDOW_MINUTES = 45
# a payment the provider itself reports as PENDING/AMBIGUOUS can settle hours later: keep
# polling it this long, then close it and ask staff to check the provider's merchant app
PENDING_GRACE_MINUTES = 180
UNCLEAR_ALERT = "PAYMENT UNCLEAR - check provider app"
# provider answers that mean "money may be moving" (Khalti "Initiated" = never paid)
_UNSETTLED = {"PENDING", "AMBIGUOUS"}
# providers polled by the job (Fonepay/COD are manual and never polled or expired here)
POLLED_PROVIDERS = ("esewa", "khalti")


def _created(payment: Payment) -> datetime:
    created = payment.created_at
    return created if created.tzinfo is not None else created.replace(tzinfo=UTC)


async def run(service: PaymentServiceImpl, now: datetime) -> int:
    """Re-check open eSewa/Khalti attempts, expire old ones, cancel unpaid orders.

    Returns the number of payments rows whose state changed.
    """
    cutoff = now - timedelta(minutes=RECHECK_WINDOW_MINUTES)
    updated = 0
    in_progress: set[int] = set()   # orders whose payment may still complete: never expire

    # 1. attempts younger than the window: ask the provider
    for payment in store.open_since(service.session_factory, cutoff):
        if payment.provider not in POLLED_PROVIDERS:
            continue
        try:
            check = await service.check_payment(payment)
        except Exception:
            log.exception("reconcile check failed for %s", payment.provider_ref)
            continue
        if check is None or check.status in ("pending", "unknown"):
            in_progress.add(payment.order_id)
            continue
        try:
            await service.apply_check(payment, check)
            updated += 1
        except Exception:
            log.exception("reconcile apply failed for %s", payment.provider_ref)

    # 2. older attempts: one last check (late payments still count), else expired
    for payment in store.open_before(service.session_factory, cutoff):
        if payment.provider not in POLLED_PROVIDERS:
            continue
        try:
            check = await service.check_payment(payment)
        except Exception:
            log.exception("reconcile final check failed for %s", payment.provider_ref)
            check = None
        unsettled = (check is not None and check.status == "pending"
                     and str(check.raw.get("status", "")).strip().upper() in _UNSETTLED)
        if unsettled and _created(payment) >= now - timedelta(minutes=PENDING_GRACE_MINUTES):
            in_progress.add(payment.order_id)
            try:
                await service.apply_check(payment, check)  # keep polling; row stays pending
            except Exception:
                log.exception("reconcile apply failed for %s", payment.provider_ref)
            continue
        quiet = check is None or check.status in ("pending", "unknown")
        if unsettled:
            order = service.orders.get(payment.order_id)
            if order is not None and order.payment_status is not PaymentStatus.PAID:
                log.error("%s payment %s still %s after %d min - staff must check",
                          payment.provider, payment.provider_ref, check.raw.get("status"),
                          PENDING_GRACE_MINUTES)
                store.set_order_alert(service.session_factory, payment.order_id,
                                      UNCLEAR_ALERT, now)
        if quiet:
            # abandoned attempt: close it without messaging the customer (the order
            # timeout sends the one cancellation notice)
            check = ProviderCheck("expired", None, None,
                                  {"reconcile": "expired after "
                                                f"{RECHECK_WINDOW_MINUTES} min"})
        try:
            await service.apply_check(payment, check, notify=not quiet)
            updated += 1
        except Exception:
            log.exception("reconcile expiry failed for %s", payment.provider_ref)

    # 3. unpaid, unclaimed orders past the payment timeout are cancelled, except those with
    #    an attempt still in progress (they are cancelled once that attempt is closed)
    try:
        expired = await service.orders.expire_unpaid(
            older_than_minutes=service.settings.order_payment_timeout_minutes,
            keep_order_ids=in_progress)
        if expired:
            log.info("reconcile: %d unpaid order(s) cancelled", expired)
    except Exception:
        log.exception("expire_unpaid failed")
    return updated
