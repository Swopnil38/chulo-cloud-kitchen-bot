"""Periodic payment reconciliation, attempt expiry and unpaid-order timeout."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from app.payments import store
from app.payments.base import ProviderCheck

if TYPE_CHECKING:
    from app.payments.service import PaymentServiceImpl

log = logging.getLogger(__name__)

RECHECK_WINDOW_MINUTES = 45
# providers polled by the job (Fonepay/COD are manual and never polled or expired here)
POLLED_PROVIDERS = ("esewa", "khalti")


async def run(service: PaymentServiceImpl, now: datetime) -> int:
    """Re-check open eSewa/Khalti attempts, expire old ones, cancel unpaid orders.

    Returns the number of payments rows whose state changed.
    """
    cutoff = now - timedelta(minutes=RECHECK_WINDOW_MINUTES)
    updated = 0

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
        quiet = check is None or check.status in ("pending", "unknown")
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

    # 3. unpaid, unclaimed orders past the payment timeout are cancelled
    try:
        expired = await service.orders.expire_unpaid(
            older_than_minutes=service.settings.order_payment_timeout_minutes)
        if expired:
            log.info("reconcile: %d unpaid order(s) cancelled", expired)
    except Exception:
        log.exception("expire_unpaid failed")
    return updated
