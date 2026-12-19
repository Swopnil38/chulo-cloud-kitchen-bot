"""Khalti ePayment (KPG-2): initiate a payment session and verify it with lookup."""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

import httpx
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import OrderView, PaymentMethod, PaymentStart
from app.core.clock import utcnow
from app.db.models import Payment
from app.payments import store
from app.payments.base import (
    CheckStatus,
    PaymentError,
    PaymentProvider,
    ProviderCheck,
    parse_amount,
    pay_link,
    public_url,
    whole_npr,
)
from app.payments.esewa import online_payment_message

log = logging.getLogger(__name__)

MIN_AMOUNT_PAISA = 1000

_STATUS_MAP: dict[str, CheckStatus] = {
    "completed": "completed",
    "pending": "pending",
    "initiated": "pending",
    "refunded": "failed",
    "partially refunded": "failed",
    "expired": "expired",
    "user canceled": "cancelled",
    "user cancelled": "cancelled",
    "canceled": "cancelled",
    "failed": "failed",
}


@dataclass(frozen=True, slots=True)
class KhaltiInitiate:
    pidx: str
    payment_url: str
    expires_at: datetime


def _parse_dt(value: object, fallback: datetime) -> datetime:
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                return dt
        except ValueError:
            pass
    return fallback


def paisa_to_npr(value: object) -> int | None:
    """Khalti amounts are paisa; returns whole NPR or None (missing / fractional / junk)."""
    if value is None:
        return None
    try:
        return whole_npr(parse_amount(value) / Decimal(100))  # type: ignore[arg-type]
    except ValueError:
        return None


class KhaltiClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient,
                 clock: Callable[[], datetime] = utcnow) -> None:
        self.settings = settings
        self.http = http
        self.clock = clock

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Key {self.settings.khalti_secret_key}",
                "Content-Type": "application/json"}

    def _url(self, path: str) -> str:
        return self.settings.khalti_base_url_resolved() + path

    async def initiate(self, order: OrderView) -> KhaltiInitiate:
        amount = order.total * 100
        if amount < MIN_AMOUNT_PAISA:
            raise PaymentError(f"Khalti needs at least Rs {MIN_AMOUNT_PAISA // 100}")
        body = {
            "return_url": public_url(self.settings, "/pay/khalti/return"),
            "website_url": self.settings.public_base_url,
            "amount": amount,
            "purchase_order_id": order.order_ref,
            "purchase_order_name": f"Order {order.order_ref}",
            "customer_info": {"name": order.customer_name, "phone": order.phone},
        }
        try:
            resp = await self.http.post(self._url("epayment/initiate/"), json=body,
                                        headers=self._headers(), timeout=10.0)
        except httpx.HTTPError as exc:
            raise PaymentError(f"Khalti initiate failed: {exc}") from exc
        if resp.status_code != 200:
            log.error("Khalti initiate HTTP %s for %s: %s", resp.status_code, order.order_ref,
                      resp.text[:500])
            raise PaymentError(f"Khalti initiate HTTP {resp.status_code}")
        try:
            data = resp.json()
            pidx, url = str(data["pidx"]), str(data["payment_url"])
        except (ValueError, KeyError, TypeError) as exc:
            raise PaymentError("Khalti initiate returned an unexpected body") from exc
        if not url.startswith("https://") and self.settings.khalti_env == "live":
            raise PaymentError("Khalti returned a non-https payment_url")
        expires_in = data.get("expires_in")
        fallback = self.clock() + timedelta(
            seconds=int(expires_in) if isinstance(expires_in, int) else 1800)
        return KhaltiInitiate(pidx=pidx, payment_url=url,
                              expires_at=_parse_dt(data.get("expires_at"), fallback))

    async def lookup(self, pidx: str) -> ProviderCheck:
        """Lookup API. 400 Expired / User canceled are mapped, not raised."""
        try:
            resp = await self.http.post(self._url("epayment/lookup/"), json={"pidx": pidx},
                                        headers=self._headers(), timeout=10.0)
        except httpx.HTTPError as exc:
            log.warning("Khalti lookup failed for %s: %s", pidx, exc)
            return ProviderCheck("unknown", None, None, {"error": str(exc)[:200]})
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        raw_status = str(data.get("status", "")).strip().lower()
        if resp.status_code not in (200, 400) or not raw_status:
            log.warning("Khalti lookup HTTP %s for %s: %s", resp.status_code, pidx,
                        resp.text[:300])
            return ProviderCheck("unknown", None, None, {"http_status": resp.status_code, **data})
        if data.get("pidx") not in (None, pidx):
            log.error("Khalti lookup for %s answered for %s", pidx, data.get("pidx"))
            return ProviderCheck("unknown", None, None, data)
        status = _STATUS_MAP.get(raw_status, "unknown")
        if resp.status_code == 400 and status == "completed":
            status = "unknown"
        txn = data.get("transaction_id")
        return ProviderCheck(status, str(txn) if txn else None,
                             paisa_to_npr(data.get("total_amount")), data)


class KhaltiProvider(PaymentProvider):
    method = PaymentMethod.KHALTI

    def __init__(self, settings: Settings, client: KhaltiClient, session_factory: sessionmaker,
                 clock: Callable[[], datetime] = utcnow) -> None:
        self.settings = settings
        self.client = client
        self.session_factory = session_factory
        self.clock = clock

    def configured(self) -> bool:
        if self.settings.app_env == "prod" and self.settings.khalti_env != "live":
            return False  # sandbox payments use public test wallets
        return bool(self.settings.khalti_secret_key)

    async def start(self, order: OrderView) -> PaymentStart:
        # the Khalti session is created lazily when the customer opens the link
        url = pay_link(self.settings, self.method, order.order_ref)
        return PaymentStart(messages=[online_payment_message(order, "Khalti", url)],
                            confirmed_now=False)

    def reusable_url(self, order: OrderView) -> str | None:
        """payment_url of an open, unexpired attempt (at least 2 minutes left)."""
        payment = store.latest_open(self.session_factory, order.id, "khalti")
        if payment is None or payment.amount != order.total:
            return None
        raw = store.load_raw(payment)
        url, expires = raw.get("payment_url"), raw.get("expires_at")
        if not isinstance(url, str) or not isinstance(expires, str):
            return None
        expires_at = _parse_dt(expires, self.clock())
        if expires_at - timedelta(minutes=2) <= self.clock():
            return None
        return url

    async def open_session(self, order: OrderView) -> str:
        """Reuse an unexpired pidx or initiate a new one. Returns the Khalti payment_url."""
        url = self.reusable_url(order)
        if url:
            return url
        init = await self.client.initiate(order)
        store.create(self.session_factory, order=order, provider="khalti",
                     provider_ref=init.pidx, status="initiated", now=self.clock(),
                     raw={"payment_url": init.payment_url,
                          "expires_at": init.expires_at.isoformat()})
        return init.payment_url

    async def check(self, payment: Payment) -> ProviderCheck:
        return await self.client.lookup(payment.provider_ref)
