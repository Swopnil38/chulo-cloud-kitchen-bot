"""Payment provider base class, pay-link tokens and shared amount helpers."""
from __future__ import annotations

import hashlib
import hmac
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, ClassVar, Literal
from urllib.parse import quote

from app.config import Settings
from app.contracts import OrderView, PaymentMethod, PaymentStart

if TYPE_CHECKING:
    from app.db.models import Payment

CheckStatus = Literal["completed", "pending", "failed", "expired", "cancelled", "unknown"]

# payments.status values that are final (no more polling)
FINAL_PAYMENT_STATUSES = ("completed", "failed", "expired", "cancelled")
OPEN_PAYMENT_STATUSES = ("initiated", "pending")


class PaymentError(RuntimeError):
    """A provider call failed (network, HTTP error, unexpected body)."""


@dataclass(frozen=True, slots=True)
class ProviderCheck:
    status: CheckStatus
    provider_txn_id: str | None
    amount: int | None          # NPR as reported by provider (None if missing or not whole rupees)
    raw: dict[str, Any] = field(default_factory=dict)


class PaymentProvider(ABC):
    method: ClassVar[PaymentMethod]

    @abstractmethod
    async def start(self, order: OrderView) -> PaymentStart: ...

    async def check(self, payment: Payment) -> ProviderCheck | None:
        """Ask the provider about one attempt. None = manual method (nothing to poll)."""
        return None

    def configured(self) -> bool:
        """False when the provider lacks the keys it needs (hidden from customers)."""
        return True


# ---------------------------------------------------------------- pay links

def link_token(secret: str, order_ref: str) -> str:
    """Short HMAC so pay links cannot be enumerated: hex HMAC-SHA256(secret, ref)[:16]."""
    digest = hmac.new(secret.encode("utf-8"), order_ref.encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()[:16]


def verify_link_token(secret: str, order_ref: str, token: str | None) -> bool:
    if not token:
        return False
    return hmac.compare_digest(link_token(secret, order_ref), token)


def link_secret(settings: Settings) -> str:
    """Secret for link tokens. Dev falls back to a fixed string so links work without .env."""
    return settings.app_secret_key or "dev-insecure-link-secret"


def public_url(settings: Settings, path: str) -> str:
    return settings.public_base_url.rstrip("/") + path


def pay_link(settings: Settings, method: PaymentMethod, order_ref: str) -> str:
    token = link_token(link_secret(settings), order_ref)
    return public_url(settings, f"/pay/{method.value}/start/{quote(order_ref)}?t={token}")


# ---------------------------------------------------------------- amounts

def parse_amount(value: str | int | float | Decimal) -> Decimal:
    """Parse a provider amount ("640.0", "1,250", 640) as Decimal. ValueError on junk."""
    if isinstance(value, bool):
        raise ValueError(f"not an amount: {value!r}")
    try:
        d = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"not an amount: {value!r}") from exc
    if not d.is_finite():
        raise ValueError(f"not an amount: {value!r}")
    return d


def whole_npr(amount: Decimal) -> int | None:
    """Decimal NPR -> int when it is a whole number of rupees, else None."""
    if amount != amount.to_integral_value():
        return None
    return int(amount)
