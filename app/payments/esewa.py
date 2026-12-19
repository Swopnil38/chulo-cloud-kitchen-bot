"""eSewa ePay v2: signed form redirect, response signature check and status API."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import OrderView, OutgoingMessage, PaymentMethod, PaymentStart, UrlButton
from app.core import text
from app.core.clock import utcnow
from app.db.models import Payment
from app.payments import store
from app.payments.base import (
    CheckStatus,
    PaymentProvider,
    ProviderCheck,
    link_secret,
    link_token,
    parse_amount,
    pay_link,
    public_url,
    whole_npr,
)

log = logging.getLogger(__name__)

SIGNED_FIELD_NAMES = "total_amount,transaction_uuid,product_code"

# eSewa status API values -> our check status. Only COMPLETE means paid.
_STATUS_MAP: dict[str, CheckStatus] = {
    "COMPLETE": "completed",
    "PENDING": "pending",
    "AMBIGUOUS": "pending",
    "NOT_FOUND": "unknown",
    "CANCELED": "cancelled",
    "CANCELLED": "cancelled",
    "FULL_REFUND": "failed",
    "PARTIAL_REFUND": "failed",
}


def online_payment_message(order: OrderView, method_title: str, url: str) -> OutgoingMessage:
    """One message: summary + pay button (keeps WhatsApp to one API call)."""
    body = (f"{text.order_summary(order)}\n\n"
            f"Pay {text.money(order.total)} with {method_title}. "
            "Type *change* to pick another method.")
    return OutgoingMessage(text=text.clip(body, 1000),
                           url_button=UrlButton(title=f"Pay with {method_title}"[:20], url=url))


class EsewaClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http = http

    @staticmethod
    def sign(secret: str, message: str) -> str:
        digest = hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).digest()
        return base64.b64encode(digest).decode("ascii")

    def build_form(self, order: OrderView, transaction_uuid: str) -> dict[str, str]:
        s = self.settings
        total = str(order.total)
        message = (f"total_amount={total},transaction_uuid={transaction_uuid},"
                   f"product_code={s.esewa_product_code}")
        token = link_token(link_secret(s), order.order_ref)
        return {
            "amount": str(order.subtotal),
            "tax_amount": "0",
            "product_service_charge": "0",
            "product_delivery_charge": str(order.delivery_fee),
            "total_amount": total,
            "transaction_uuid": transaction_uuid,
            "product_code": s.esewa_product_code,
            "success_url": public_url(s, "/pay/esewa/success"),
            "failure_url": public_url(s, f"/pay/esewa/failure?u={transaction_uuid}&t={token}"),
            "signed_field_names": SIGNED_FIELD_NAMES,
            "signature": self.sign(s.esewa_secret_key, message),
        }

    @staticmethod
    def decode_response(data_b64: str) -> dict[str, Any]:
        """Decode the `data` query value eSewa appends to success_url. ValueError on junk."""
        if not data_b64 or len(data_b64) > 8192:
            raise ValueError("missing or oversized data")
        # a '+' left un-encoded in the query string arrives as ' '; accept url-safe too
        cleaned = (data_b64.strip().replace(" ", "+").replace("-", "+").replace("_", "/")
                   .rstrip("="))
        padded = cleaned + "=" * (-len(cleaned) % 4)
        try:
            raw = base64.b64decode(padded, validate=True)
            data = json.loads(raw.decode("utf-8"))
        except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
            raise ValueError("data is not base64 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("data is not a JSON object")
        return data

    def verify_response(self, data: dict[str, Any]) -> bool:
        """Rebuild the signed message from the named fields (raw values, in order)."""
        names_raw = data.get("signed_field_names")
        signature = data.get("signature")
        if not isinstance(names_raw, str) or not isinstance(signature, str) or not names_raw:
            return False
        names = [n.strip() for n in names_raw.split(",") if n.strip()]
        required = {"transaction_uuid", "total_amount", "product_code", "status"}
        if not required.issubset(names):
            return False
        parts = []
        for name in names:
            if name not in data or data[name] is None or isinstance(data[name], dict | list):
                return False
            parts.append(f"{name}={data[name]}")
        expected = self.sign(self.settings.esewa_secret_key, ",".join(parts))
        return hmac.compare_digest(expected, signature)

    @staticmethod
    def parse_amount(value: str | int | float) -> Decimal:
        return parse_amount(value)

    async def status(self, transaction_uuid: str, total_amount: int) -> ProviderCheck:
        """Status API. `total_amount` must come from OUR order row, never from a callback."""
        params = {"product_code": self.settings.esewa_product_code,
                  "total_amount": str(total_amount), "transaction_uuid": transaction_uuid}
        try:
            resp = await self.http.get(self.settings.esewa_status_url_resolved(), params=params,
                                       timeout=10.0)
        except httpx.HTTPError as exc:
            log.warning("eSewa status call failed for %s: %s", transaction_uuid, exc)
            return ProviderCheck("unknown", None, None, {"error": str(exc)[:200]})
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if resp.status_code >= 500 or (resp.status_code != 200 and "status" not in body):
            log.warning("eSewa status HTTP %s for %s: %s", resp.status_code, transaction_uuid,
                        resp.text[:300])
            return ProviderCheck("unknown", None, None,
                                 {"http_status": resp.status_code, **body})
        raw_status = str(body.get("status", "")).upper()
        status = _STATUS_MAP.get(raw_status, "unknown")
        if body.get("transaction_uuid") not in (None, transaction_uuid):
            log.error("eSewa status for %s answered for another uuid %s", transaction_uuid,
                      body.get("transaction_uuid"))
            return ProviderCheck("unknown", None, None, body)
        amount: int | None = None
        if body.get("total_amount") is not None:
            try:
                amount = whole_npr(parse_amount(body["total_amount"]))
            except ValueError:
                amount = None
        ref = body.get("ref_id")
        return ProviderCheck(status, str(ref) if ref else None, amount, body)


class EsewaProvider(PaymentProvider):
    method = PaymentMethod.ESEWA

    def __init__(self, settings: Settings, client: EsewaClient, session_factory: sessionmaker,
                 clock: Callable[[], datetime] = utcnow) -> None:
        self.settings = settings
        self.client = client
        self.session_factory = session_factory
        self.clock = clock

    def configured(self) -> bool:
        s = self.settings
        if s.app_env == "prod" and s.esewa_env != "live":
            return False  # public test credentials would "pay" real orders for free
        return bool(s.esewa_product_code and s.esewa_secret_key)

    async def start(self, order: OrderView) -> PaymentStart:
        url = pay_link(self.settings, self.method, order.order_ref)
        return PaymentStart(messages=[online_payment_message(order, "eSewa", url)],
                            confirmed_now=False)

    def new_attempt(self, order: OrderView) -> Payment:
        """New payments row; transaction_uuid = f"{order_ref}-{n}" (unique per attempt)."""
        for _ in range(3):
            n = store.next_attempt_number(self.session_factory, order.id, "esewa")
            payment, created = store.get_or_create(
                self.session_factory, order=order, provider="esewa",
                provider_ref=f"{order.order_ref}-{n}", status="initiated", now=self.clock())
            if created:
                return payment
        raise RuntimeError(f"could not create an eSewa attempt for {order.order_ref}")

    async def check(self, payment: Payment) -> ProviderCheck:
        # amount comes from the payments row, which copied the DB order total
        return await self.client.status(payment.provider_ref, payment.amount)
