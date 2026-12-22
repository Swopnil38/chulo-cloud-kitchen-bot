"""Tap-to-order web page: signed personal links and the order request the page sends.

The bot sends a WhatsApp customer a link like https://<PUBLIC_BASE_URL>/o/<token>. The token
names one customer (channel + user id), expires after WEB_ORDER_LINK_MINUTES and is signed with
HMAC-SHA256, so nobody can make a link for someone else or change the customer in it. There is no
login: the link is the key, like a password-reset link. One link places at most one order (its
random nonce becomes the order's source id), so a double tap or a reload never orders twice.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.config import Settings
from app.contracts import Channel, PaymentMethod

log = logging.getLogger(__name__)

TOKEN_PREFIX = "v1"
SIG_BYTES = 16                       # 128-bit truncated HMAC-SHA256
NONCE_BYTES = 9                      # 72 random bits, 12 base64url characters
MAX_TOKEN_LENGTH = 400
RECEIPT_GRACE = timedelta(days=1)    # the receipt stays readable this long after expiry
_ITEM_CODE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_B64 = re.compile(r"^[A-Za-z0-9_-]+$")
_dev_secret = secrets.token_urlsafe(32)


class LinkError(ValueError):
    """The link is malformed, forged or expired."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason    # "invalid" or "expired"


@dataclass(frozen=True, slots=True)
class OrderLink:
    channel: Channel
    user_id: str
    expires_at: datetime
    nonce: str

    @property
    def source_id(self) -> str:
        """Order.source_message_id of the one order this link may place."""
        return f"web.{self.nonce}"


def link_secret(settings: Settings) -> bytes:
    """WEB_ORDER_SECRET, else a key derived from APP_SECRET_KEY, else (dev only) a per-run key.

    Deriving keeps existing installs working after an update without a new .env value; the
    derived key is not the app secret itself, so a leaked link says nothing about it.
    """
    if settings.web_order_secret:
        return settings.web_order_secret.encode("utf-8")
    if settings.app_secret_key:
        return hmac.new(settings.app_secret_key.encode("utf-8"), b"chulo web order links",
                        hashlib.sha256).digest()
    return _dev_secret.encode("utf-8")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    if not _B64.match(value):
        raise LinkError("invalid")
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError) as exc:
        raise LinkError("invalid") from exc


def _sign(secret: bytes, body: str) -> str:
    return _b64(hmac.new(secret, f"{TOKEN_PREFIX}.{body}".encode(), hashlib.sha256)
                .digest()[:SIG_BYTES])


def make_token(settings: Settings, channel: Channel, user_id: str, now: datetime,
               *, nonce: str | None = None) -> str:
    expires = int((now + timedelta(minutes=settings.web_order_link_minutes)).timestamp())
    nonce = nonce or _b64(secrets.token_bytes(NONCE_BYTES))
    body = _b64(f"{channel.value}|{user_id}|{expires}|{nonce}".encode())
    return f"{body}.{_sign(link_secret(settings), body)}"


def read_token(settings: Settings, token: str, now: datetime, *,
               grace: timedelta = timedelta(0)) -> OrderLink:
    """Check the signature, then the expiry (plus `grace`). Raises LinkError."""
    if not token or len(token) > MAX_TOKEN_LENGTH or token.count(".") != 1:
        raise LinkError("invalid")
    body, sig = token.split(".")
    if not hmac.compare_digest(_sign(link_secret(settings), body).encode(), sig.encode()):
        raise LinkError("invalid")
    try:
        channel_s, user_id, expires_s, nonce = _unb64(body).decode("utf-8").split("|")
        channel = Channel(channel_s)
        expires_at = datetime.fromtimestamp(int(expires_s), tz=now.tzinfo)
    except (ValueError, UnicodeDecodeError) as exc:
        raise LinkError("invalid") from exc
    if not user_id or not nonce:
        raise LinkError("invalid")
    link = OrderLink(channel=channel, user_id=user_id, expires_at=expires_at, nonce=nonce)
    if now > expires_at + grace:
        raise LinkError("expired")
    return link


def link_url(settings: Settings, token: str) -> str:
    return f"{settings.public_base_url.rstrip('/')}/o/{token}"


def form_key(settings: Settings, link: OrderLink) -> str:
    """Hidden form field that ties a POST to the page this link rendered (CSRF check)."""
    return _b64(hmac.new(link_secret(settings), f"form.{link.nonce}".encode(),
                         hashlib.sha256).digest()[:SIG_BYTES])


def valid_item_code(code: str) -> bool:
    return bool(_ITEM_CODE.match(code))


@dataclass(frozen=True, slots=True)
class WebOrderRequest:
    """What the order page posts, already parsed. Amounts are never taken from the page."""

    link: OrderLink
    quantities: dict[str, int]
    name: str
    phone: str
    address: str
    note: str | None
    method: PaymentMethod


class WebOrderError(ValueError):
    """The order cannot be placed as sent; `errors` maps a form field ("form" for the whole
    order) to a message for the customer."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


@dataclass
class SlidingWindowLimiter:
    """At most `limit` hits per key in a rolling `window` seconds (in memory, per process)."""

    limit: int
    window: float = 60.0
    _hits: dict[str, deque[float]] = field(default_factory=dict)

    def has_room(self, key: str, now: float | None = None) -> bool:
        """Would `allow(key)` pass now? Records nothing."""
        if self.limit <= 0:
            return True
        now = time.monotonic() if now is None else now
        q = self._hits.get(key)
        return q is None or sum(1 for t in q if now - t < self.window) < self.limit

    def allow(self, key: str, now: float | None = None) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic() if now is None else now
        q = self._hits.setdefault(key, deque())
        while q and now - q[0] >= self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self._hits) > 10_000:
            for k in [k for k, v in self._hits.items() if not v]:
                del self._hits[k]
        return True
