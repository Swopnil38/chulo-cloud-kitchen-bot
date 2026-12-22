"""Web store: cart quotes, checkout and order-tracking links for the public shop at "/".

The cart lives in the customer's browser (localStorage) as item codes and quantities only.
Every price, fee and total shown or charged comes from here, re-computed from the menu on each
request; the browser's numbers are never read. Orders go through the same OrderService and
PaymentService as chat orders (channel "web", customer id = the 10-digit phone), so the kitchen
board, ticket printer, Excel log, payment pages and reconciliation all work unchanged.

Abuse guards live in the routes (same-site check, rate limits, honeypot); this module adds the
signed form token, whose random nonce is also the order's source id, so a double tap or a
resubmitted form places one order, never two.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime

from app.config import Settings
from app.contracts import Channel, OrderView, OutgoingMessage, PaymentMethod, UrlButton
from app.core import clock, text
from app.core.cart import MAX_LINES, MAX_QTY, Cart, delivery_fee
from app.core.liquor import LiquorState, liquor_state
from app.core.menu import Menu, MenuItem
from app.core.messages import t
from app.core.offers import NO_OFFERS, Applied, Offer, apply_offers, load_offers
from app.core.slots import Slot, pick_slot
from app.core.weborder import link_secret as _web_secret
from app.payments.base import link_secret as _pay_secret
from app.payments.base import link_token, verify_link_token

log = logging.getLogger(__name__)

FORM_TOKEN_MINUTES = 180            # a checkout page left open this long must be reloaded
MAX_CART_TEXT = 1200                # "CODE:2,CODE:1,..." for MAX_LINES lines fits easily
MAX_LANDMARK = 80
_LINE_RE = re.compile(r"^([A-Z0-9-]{2,40}):(\d{1,3})$")
_B64 = re.compile(r"^[A-Za-z0-9_-]+$")


class StoreError(ValueError):
    """The order cannot be placed as sent; `errors` maps a form field ("form" = whole order)
    to a message for the customer."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


# ---------------------------------------------------------------- cart text

def parse_cart(raw: str) -> tuple[dict[str, int], bool]:
    """'CODE:2,CODE:1' -> ({code: qty}, ok). Bad parts make ok False and are skipped;
    quantities are capped at MAX_QTY and the cart at MAX_LINES lines."""
    out: dict[str, int] = {}
    ok = True
    if len(raw) > MAX_CART_TEXT:
        return {}, False
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        m = _LINE_RE.match(part)
        if m is None:
            ok = False
            continue
        qty = int(m.group(2))
        if qty <= 0:
            continue
        if qty > MAX_QTY:
            ok = False
            qty = MAX_QTY
        code = m.group(1)
        if code not in out and len(out) >= MAX_LINES:
            ok = False
            continue
        out[code] = min(out.get(code, 0) + qty, MAX_QTY)
    return out, ok


def cart_text(quantities: dict[str, int]) -> str:
    return ",".join(f"{code}:{qty}" for code, qty in quantities.items())


# ---------------------------------------------------------------- quote

@dataclass(frozen=True, slots=True)
class QuoteLine:
    item: MenuItem
    qty: int
    line_total: int
    blocked: str = ""     # why it cannot be ordered now ("" = fine)


@dataclass(frozen=True, slots=True)
class Quote:
    lines: tuple[QuoteLine, ...]
    removed: tuple[str, ...]          # codes no longer on the menu / unavailable
    subtotal: int
    delivery_fee: int
    total: int
    min_order: int
    free_above: int
    is_open: bool
    hours: str
    liquor: LiquorState
    problems: tuple[str, ...] = field(default=())
    offers: Applied = NO_OFFERS
    free_offer_above: int = 0          # lowest live "free delivery over" threshold (0 = none)

    @property
    def discount(self) -> int:
        return self.offers.total

    @property
    def items_total(self) -> int:
        """Items after discounts (what free delivery is measured against)."""
        return self.subtotal - self.discount

    @property
    def item_count(self) -> int:
        return sum(ln.qty for ln in self.lines)

    @property
    def has_liquor(self) -> bool:
        return any(ln.item.is_liquor for ln in self.lines)

    @property
    def below_minimum(self) -> int:
        """Rupees still missing to reach the minimum order (0 = reached)."""
        return max(self.min_order - self.subtotal, 0) if self.lines else self.min_order

    @property
    def to_free_delivery(self) -> int:
        """Rupees still missing for free delivery (0 = free or never free)."""
        thresholds = [t for t in (self.free_above, self.free_offer_above) if t > 0]
        if not thresholds or not self.lines or self.delivery_fee == 0:
            return 0
        return max(min(thresholds) - self.items_total, 0)

    @property
    def can_checkout(self) -> bool:
        return not self.problems

    def as_json(self) -> dict:
        return {
            "lines": [{"code": ln.item.code, "name": ln.item.name, "size": ln.item.size,
                       "price": ln.item.price, "qty": ln.qty, "total": ln.line_total,
                       "liquor": ln.item.is_liquor, "blocked": ln.blocked}
                      for ln in self.lines],
            "removed": list(self.removed),
            "subtotal": self.subtotal, "delivery_fee": self.delivery_fee, "total": self.total,
            "discount": self.discount,
            "offers": [{"id": d.offer_id, "label": d.label, "amount": d.amount}
                       for d in self.offers.discounts],
            "free_delivery_offer": (self.offers.free_delivery.free_label
                                    if self.offers.free_delivery else ""),
            "count": self.item_count, "min_order": self.min_order,
            "below_minimum": self.below_minimum if self.lines else 0,
            "free_above": self.free_above, "to_free_delivery": self.to_free_delivery,
            "open": self.is_open, "hours": self.hours,
            "has_liquor": self.has_liquor, "liquor_note": self.liquor.note,
            "min_age": self.liquor.min_age,
            "problems": list(self.problems), "can_checkout": self.can_checkout,
        }


def item_blocked(item: MenuItem, liquor: LiquorState) -> str:
    if not item.available:
        return "Not available today."
    if item.is_liquor and not liquor.sellable:
        return liquor.note
    return ""


def visible(item: MenuItem, settings: Settings) -> bool:
    """Shown in the store at all: available, and liquor only while LIQUOR_ENABLED."""
    return item.available and (not item.is_liquor or settings.liquor_enabled)


def quote(menu: Menu, settings: Settings, quantities: dict[str, int],
          now: datetime, offers: list[Offer] | None = None) -> Quote:
    liquor = liquor_state(now, settings)
    lines: list[QuoteLine] = []
    removed: list[str] = []
    for code, qty in quantities.items():
        item = menu.get_item(code)
        if item is None or not visible(item, settings):
            removed.append(code)
            continue
        lines.append(QuoteLine(item, qty, item.price * qty, item_blocked(item, liquor)))
    subtotal = sum(ln.line_total for ln in lines if not ln.blocked)
    today = clock.to_local(now, settings.timezone).date()
    applied, after = apply_offers(offers or [], [(ln.item, ln.qty) for ln in lines
                                                 if not ln.blocked], today, menu)
    fee = 0 if applied.free_delivery is not None else delivery_fee(after, settings)
    free_offer = min((o.amount for o in offers or [] if o.live(today)
                      and o.kind == "free_delivery_over"), default=0)
    open_now = clock.is_open(now, settings)
    problems: list[str] = []
    if not lines:
        problems.append("Your cart is empty. Add something from the menu.")
    if any(ln.blocked for ln in lines):
        problems.append(next(ln.blocked for ln in lines if ln.blocked)
                        + " Remove those items to order.")
    if not open_now:
        problems.append(text.closed_now(settings).replace("*", ""))
    if lines and subtotal < settings.min_order_npr:
        problems.append(f"Minimum order is {text.money(settings.min_order_npr)}. Add "
                        f"{text.money(settings.min_order_npr - subtotal)} more.")
    return Quote(lines=tuple(lines), removed=tuple(removed), subtotal=subtotal,
                 delivery_fee=fee, total=after + fee, min_order=settings.min_order_npr,
                 free_above=settings.free_delivery_above_npr, is_open=open_now,
                 hours=clock.opening_text(settings), liquor=liquor,
                 problems=tuple(problems), offers=applied, free_offer_above=free_offer)


# ---------------------------------------------------------------- signed tokens

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _form_sig(settings: Settings, nonce: str, ts: int) -> str:
    return _b64(hmac.new(_web_secret(settings), f"store-form.{nonce}.{ts}".encode(),
                         hashlib.sha256).digest()[:16])


def make_form_token(settings: Settings, now: datetime) -> str:
    """'<nonce>.<unix time>.<sig>': proves the checkout form came from this server and names
    the one order it may place."""
    nonce = _b64(secrets.token_bytes(12))
    ts = int(now.timestamp())
    return f"{nonce}.{ts}.{_form_sig(settings, nonce, ts)}"


def read_form_token(settings: Settings, token: str, now: datetime) -> str | None:
    """The token's nonce, or None if it is forged, malformed or older than the limit."""
    parts = (token or "").split(".")
    if len(parts) != 3 or len(token) > 120:
        return None
    nonce, ts_s, sig = parts
    if not _B64.match(nonce) or not ts_s.isdigit() or not _B64.match(sig):
        return None
    if not hmac.compare_digest(_form_sig(settings, nonce, int(ts_s)).encode(), sig.encode()):
        return None
    age = now.timestamp() - int(ts_s)
    if age < -300 or age > FORM_TOKEN_MINUTES * 60:
        return None
    return nonce


def track_token(settings: Settings, order_ref: str) -> str:
    return link_token(_pay_secret(settings), f"track:{order_ref}")


def verify_track_token(settings: Settings, order_ref: str, token: str | None) -> bool:
    return verify_link_token(_pay_secret(settings), f"track:{order_ref}", token)


def track_path(settings: Settings, order_ref: str) -> str:
    return f"/track/{order_ref}?t={track_token(settings, order_ref)}"


def track_url(settings: Settings, order_ref: str) -> str:
    return settings.public_base_url.rstrip("/") + track_path(settings, order_ref)


# ---------------------------------------------------------------- checkout

@dataclass(frozen=True, slots=True)
class Checkout:
    """A checkout form, already cleaned by the route. Amounts are never part of it."""

    nonce: str
    quantities: dict[str, int]
    name: str
    phone: str            # normalised 10 digits
    address: str
    landmark: str
    note: str | None
    method: PaymentMethod
    age_confirmed: bool
    slot: str = ""        # "" / "asap" or "HH:MM" later today (app/core/slots.py)


def delivery_address(address: str, landmark: str) -> str:
    return f"{address} (near {landmark})" if landmark else address


def check(menu: Menu, settings: Settings, methods: list[PaymentMethod], co: Checkout,
          now: datetime, offers: list[Offer] | None = None) -> tuple[Quote, Slot | None]:
    """Every rule a web order must pass; raises StoreError with the customer's next step."""
    q = quote(menu, settings, co.quantities, now, offers)
    if q.removed:
        raise StoreError({"form": "Some items are no longer available and were taken out of "
                                  "your cart. Check your cart and order again."})
    if q.problems:
        raise StoreError({"form": q.problems[0]})
    if q.has_liquor and not co.age_confirmed:
        raise StoreError({"age": f"Your cart has liquor. Confirm you are "
                                 f"{settings.liquor_min_age} or older and will show ID."})
    if co.method not in methods:
        raise StoreError({"method": t("pay_method_unavailable").replace("*", "")})
    slot, ok = pick_slot(co.slot, now, settings)
    if not ok:
        raise StoreError({"slot": "That delivery time is no longer available. Choose another "
                                  "time."})
    if slot is not None and q.has_liquor and not liquor_state(slot.at, settings).sellable:
        raise StoreError({"slot": f"Liquor is delivered {q.liquor.hours} only. Choose an "
                                  f"earlier time or remove the liquor."})
    return q, slot


def placed_message(settings: Settings, order: OrderView) -> OutgoingMessage:
    """The WhatsApp notice for a new web order (sent only if WhatsApp is set up)."""
    url = track_url(settings, order.order_ref)
    name = text.first_name(order.customer_name)
    if order.payment_method is PaymentMethod.COD:
        body = t("store_placed_cod", name=name, ref=order.order_ref,
                 total=text.money(order.total), url=url)
    else:
        body = t("store_placed_online", name=name, ref=order.order_ref,
                 total=text.money(order.total), url=url,
                 method=text.method_title(order.payment_method))
    if order.age_check:
        body += "\n" + t("store_liquor_id", age=settings.liquor_min_age)
    return OutgoingMessage(text=text.clip(body.replace("  ", " "), 1000),
                           url_button=UrlButton(title="Track order", url=url))


class StoreService:
    """Places web store orders through the shared order and payment services."""

    def __init__(self, *, settings: Settings, orders, payments, notifier,
                 now=clock.utcnow) -> None:
        self.settings = settings
        self.orders = orders
        self.payments = payments
        self.notifier = notifier
        self.now = now
        self.offers: list[Offer] = []
        self.offer_problems: list[str] = []
        self.reload_offers()

    def reload_offers(self) -> None:
        """Reads data/offers.yaml again (the kitchen board's Reload menu calls this)."""
        if self.settings.offers_file:
            self.offers, self.offer_problems = load_offers(self.settings.offers_file,
                                                           self.menu)
        else:
            self.offers, self.offer_problems = [], []

    def live_offers(self) -> list[Offer]:
        today = clock.to_local(self.now(), self.settings.timezone).date()
        return [o for o in self.offers if o.live(today)]

    @property
    def menu(self) -> Menu:
        return self.orders.menu      # follows "Reload menu" on the kitchen board

    def quote(self, quantities: dict[str, int]) -> Quote:
        return quote(self.menu, self.settings, quantities, self.now(), self.offers)

    async def place(self, co: Checkout) -> tuple[OrderView, bool]:
        """(order, created now). A repeated form (same nonce) returns the first order."""
        source = f"store.{co.nonce}"
        existing = self.orders.get_by_source(source)
        if existing is not None:
            return existing, False
        q, slot = check(self.menu, self.settings, self.payments.available_methods(), co,
                        self.now(), self.offers)
        cart = Cart()
        for ln in q.lines:
            cart.add(ln.item.code, ln.qty)
        order = self.orders.create_order(
            channel=Channel.WEB, user_id=co.phone, cart=cart, name=co.name, phone=co.phone,
            address=delivery_address(co.address, co.landmark), note=co.note, method=co.method,
            source_message_id=source, discount=q.discount, offer_note=q.offers.note or None,
            delivery_fee=q.delivery_fee, deliver_at=slot.at if slot else None)
        try:
            await self.payments.start(order)       # COD: confirmed, printed, logged now
        except Exception:
            log.exception("payment start failed for web order %s", order.order_ref)
        view = self.orders.get(order.id) or order
        log.info("web order %s placed (%s, Rs %d)", view.order_ref, view.payment_method,
                 view.total)
        return view, True

    async def notify_placed(self, order: OrderView) -> None:
        try:
            await self.notifier.send(Channel.WEB, order.channel_user_id,
                                     [placed_message(self.settings, order)])
        except Exception:
            log.exception("WhatsApp notice for web order %s failed", order.order_ref)
