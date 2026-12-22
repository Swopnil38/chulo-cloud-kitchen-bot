"""Tap-to-order page: /o/<token>, the personal link the bot sends on WhatsApp.

GET shows the menu with + / - buttons and a checkout form (or, once this link has placed its
order, the receipt). POST places the order through the conversation engine, so every chat rule
applies, then redirects back to the receipt (post/redirect/get). Reachable through the tunnel
(TunnelGuardMiddleware lets /o/ through); everything it shows is inline, so no other path is
exposed.

Security: the token is HMAC-signed and names one customer; it expires; a POST must carry the
page's form key and come from this site (Origin / Referer / Sec-Fetch-Site); requests are rate
limited per address and per link; prices and totals are always computed here, never read from
the page; item codes must be on the menu and quantities are capped.
"""
from __future__ import annotations

import hmac
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select

from app.channels.base import strip_bold
from app.container import Container
from app.contracts import OrderStatus, OrderView, PaymentMethod
from app.core import clock, text
from app.core.cart import MAX_LINES, MAX_QTY, Cart
from app.core.locks import user_lock
from app.core.messages import t
from app.core.orders import is_unpaid_awaiting
from app.core.validators import (
    clean_address,
    clean_name,
    clean_note,
    normalize_np_phone,
    phone_from_wa_id,
)
from app.core.weborder import (
    RECEIPT_GRACE,
    LinkError,
    OrderLink,
    SlidingWindowLimiter,
    WebOrderError,
    WebOrderRequest,
    form_key,
    read_token,
    valid_item_code,
)
from app.db.models import ConversationSession, Customer
from app.payments.base import pay_link
from app.web.deps import get_container
from app.web.public_routes import PAYMENT_LABELS, open_state

log = logging.getLogger(__name__)

ContainerDep = Annotated[Container, Depends(get_container)]
router = APIRouter()

MAX_FORM_BYTES = 16_000
MAX_FIELDS = 80
PAGE_HEADERS = {"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                "Content-Security-Policy": "frame-ancestors 'none'",
                "X-Content-Type-Options": "nosniff",
                # not no-referrer: with it browsers post the form with "Origin: null", which the
                # same-site check must refuse; same-origin sends nothing to other sites
                "Referrer-Policy": "same-origin"}
STATUS_LABELS = {
    OrderStatus.AWAITING_PAYMENT: "Waiting for payment",
    OrderStatus.CONFIRMED: "Confirmed, the kitchen has it",
    OrderStatus.PREPARING: "Being cooked",
    OrderStatus.READY: "Ready, waiting for the rider",
    OrderStatus.OUT_FOR_DELIVERY: "On the way",
    OrderStatus.DELIVERED: "Delivered",
    OrderStatus.CANCELLED: "Cancelled",
}


@dataclass
class _Limits:
    pages: SlidingWindowLimiter      # GET, per client address
    posts: SlidingWindowLimiter      # POST, per client address
    links: SlidingWindowLimiter      # POST, per link


def _limits(c: Container) -> _Limits:
    limits = getattr(c, "_web_order_limits", None)
    if limits is None:
        limits = _Limits(SlidingWindowLimiter(60), SlidingWindowLimiter(20),
                         SlidingWindowLimiter(8))
        object.__setattr__(c, "_web_order_limits", limits)
    return limits


def client_address(request: Request) -> str:
    """The visitor's address: Cloudflare's header through the tunnel, else the socket peer."""
    return (request.headers.get("cf-connecting-ip")
            or (request.client.host if request.client else "unknown"))


def same_site(request: Request, c: Container) -> bool:
    """Refuse cross-site form posts: Origin (or Referer) must be this site when sent."""
    if request.headers.get("sec-fetch-site", "") == "cross-site":
        return False
    allowed = {urlsplit(c.settings.public_base_url).netloc.lower(),
               request.headers.get("host", "").lower()} - {""}
    for header in ("origin", "referer"):
        value = request.headers.get(header)
        if value:
            return value != "null" and urlsplit(value).netloc.lower() in allowed
    return True   # no Origin, no Referer (some old browsers): the form key still applies


def _plain(value: str) -> str:
    """messages.yaml uses WhatsApp *bold* / _italic_: plain text on the page."""
    return strip_bold(value).replace("_", "")


def _chat_url(c: Container) -> str | None:
    digits = "".join(ch for ch in c.settings.whatsapp_chat_number if ch.isdigit())
    return f"https://wa.me/{digits}" if len(digits) >= 8 else None


def _notice(request: Request, c: Container, status: int, title: str, message: str) -> Response:
    url = _chat_url(c)
    return c.templates.TemplateResponse(request, "error.html", {
        "kitchen_name": c.settings.kitchen_name, "staff": False, "status": status,
        "title": title, "message": message, "subtitle": "Order page",
        "action_url": url, "action_text": "Open WhatsApp" if url else None,
    }, status_code=status, headers=PAGE_HEADERS)


def _expired(request: Request, c: Container) -> Response:
    return _notice(request, c, 410, "This order link has expired",
                   _plain(t("web_order_expired")))


def _not_found(request: Request, c: Container) -> Response:
    return _notice(request, c, 404, "This link does not work",
                   "Send \"menu\" in the WhatsApp chat and we'll send you a new order link.")


def _read(request: Request, c: Container, token: str, *,
          receipt: bool) -> OrderLink | Response:
    try:
        link = read_token(c.settings, token, clock.utcnow(),
                          grace=RECEIPT_GRACE if receipt else timedelta(0))
    except LinkError as exc:
        return _expired(request, c) if exc.reason == "expired" else _not_found(request, c)
    if not c.settings.web_order_for(link.channel):
        return _not_found(request, c)
    return link


# ---------------------------------------------------------------- page data

def _saved(c: Container, link: OrderLink) -> tuple[dict[str, str], dict[str, int]]:
    """(saved delivery details, quantities in the chat cart) for this customer."""
    with c.session_factory() as db:
        customer = db.scalar(select(Customer).where(
            Customer.channel == str(link.channel), Customer.channel_user_id == link.user_id))
        sess = db.scalar(select(ConversationSession).where(
            ConversationSession.channel == str(link.channel),
            ConversationSession.channel_user_id == link.user_id))
        details = {"name": (customer.name or "") if customer else "",
                   "phone": (customer.phone or "") if customer else "",
                   "address": (customer.address or "") if customer else ""}
        cart = Cart.from_json(sess.cart_json if sess else None)
    if not details["name"] and customer is not None and customer.display_name:
        details["name"] = clean_name(customer.display_name) or ""
    if not details["phone"]:
        details["phone"] = phone_from_wa_id(link.user_id) or ""
    return details, {ln.code: ln.qty for ln in cart.lines}


def _menu_page(request: Request, c: Container, token: str, link: OrderLink, *,
               values: dict[str, Any] | None = None,
               quantities: dict[str, int] | None = None,
               errors: dict[str, str] | None = None, status_code: int = 200) -> Response:
    s = c.settings
    saved, cart_qty = _saved(c, link)
    methods = [m for m in c.payments.available_methods() if m in PAYMENT_LABELS]
    values = values or {**saved, "note": "",
                        "method": (PaymentMethod.COD if PaymentMethod.COD in methods
                                   else methods[0] if methods else PaymentMethod.COD).value}
    qty = quantities if quantities is not None else cart_qty
    # liquor needs the 18+ check: it is sold in the web store and the chat, not on this page
    menu = [(cat, c.menu.available_items(cat.id)) for cat in c.menu.available_categories()
            if not cat.is_liquor]
    has_saved = bool(saved["name"] and saved["address"])
    return c.templates.TemplateResponse(request, "order.html", {
        "kitchen_name": s.kitchen_name,
        "token": token,
        "form_key": form_key(s, link),
        "state": open_state(c),
        "menu": menu,
        "qty": qty,
        "max_qty": MAX_QTY,
        "max_lines": MAX_LINES,
        "money": text.money,
        "fee": s.delivery_fee_npr,
        "free_above": s.free_delivery_above_npr,
        "min_order": s.min_order_npr,
        "methods": [(m.value, PAYMENT_LABELS[m]) for m in methods],
        "values": values,
        "has_saved": has_saved,
        "errors": errors or {},
        "expires": clock.format_time(clock.to_local(link.expires_at, s.timezone).time()),
        "chat_url": _chat_url(c),
    }, status_code=status_code, headers=PAGE_HEADERS)


def _receipt_page(request: Request, c: Container, order: OrderView, *,
                  placed: bool) -> Response:
    s = c.settings
    pay_url = None
    fonepay_qr = False
    if is_unpaid_awaiting(order):
        if order.payment_method in (PaymentMethod.ESEWA, PaymentMethod.KHALTI):
            pay_url = pay_link(s, order.payment_method, order.order_ref)
        elif order.payment_method is PaymentMethod.FONEPAY:
            fonepay_qr = True
    return c.templates.TemplateResponse(request, "order_receipt.html", {
        "kitchen_name": s.kitchen_name,
        "order": order,
        "placed": placed,
        "placed_text": _plain(t("web_order_placed", ref=order.order_ref)),
        "money": text.money,
        "method": PAYMENT_LABELS.get(order.payment_method, order.payment_method.value),
        "status": STATUS_LABELS.get(order.status, order.status.value),
        "cancelled": order.status is OrderStatus.CANCELLED,
        "cod": order.payment_method is PaymentMethod.COD,
        "awaiting": is_unpaid_awaiting(order),
        "pay_url": pay_url,
        "fonepay_qr": fonepay_qr,
        "eta": _plain(t("eta")),
        "chat_url": _chat_url(c),
    }, headers=PAGE_HEADERS)


# ---------------------------------------------------------------- form parsing

def _parse(c: Container, form: Any) -> tuple[dict[str, int], dict[str, Any], dict[str, str]]:
    """(quantities, values to show again, field errors). Nothing priced from the form."""
    errors: dict[str, str] = {}
    quantities: dict[str, int] = {}
    for key, raw in form.multi_items():
        if not key.startswith("q_"):
            continue
        code = key[2:]
        if not valid_item_code(code):
            errors["form"] = t("web_order_failed")
            continue
        value = str(raw).strip() or "0"
        if not value.isdigit() or int(value) > MAX_QTY:
            errors["form"] = t("qty_invalid", low=0, high=MAX_QTY)
            continue
        if int(value) > 0:
            quantities[code] = int(value)
    values = {k: str(form.get(k) or "")[:400] for k in ("name", "phone", "address", "note",
                                                         "method")}
    if clean_name(values["name"]) is None:
        errors["name"] = t("invalid_name")
    if normalize_np_phone(values["phone"]) is None:
        errors["phone"] = t("invalid_phone")
    if clean_address(values["address"]) is None:
        errors["address"] = t("invalid_address")
    try:
        method = PaymentMethod(values["method"])
        if method not in c.payments.available_methods():
            raise ValueError(method)
    except ValueError:
        errors["method"] = t("pay_method_unavailable")
    if not quantities and "form" not in errors:
        errors["form"] = t("web_order_empty")
    elif len(quantities) > MAX_LINES:
        errors["form"] = t("cart_full", max=MAX_LINES)
    return quantities, values, {k: _plain(v) for k, v in errors.items()}


# ---------------------------------------------------------------- routes

@router.get("/o/{token}", include_in_schema=False)
async def order_page(token: str, request: Request, c: ContainerDep) -> Response:
    if not _limits(c).pages.allow(client_address(request)):
        return _notice(request, c, 429, "Too many requests",
                       "Please wait a minute, then open the link again.")
    link = _read(request, c, token, receipt=True)
    if isinstance(link, Response):
        return link
    order = c.orders.get_by_source(link.source_id)
    if order is not None:
        return _receipt_page(request, c, order, placed=request.query_params.get("placed") == "1")
    if clock.utcnow() > link.expires_at:
        return _expired(request, c)
    return _menu_page(request, c, token, link)


@router.post("/o/{token}", include_in_schema=False)
async def place_order(token: str, request: Request, c: ContainerDep) -> Response:
    limits = _limits(c)
    if not limits.posts.allow(client_address(request)):
        return _notice(request, c, 429, "Too many requests",
                       "Please wait a minute, then press Place order again.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_FORM_BYTES:
        return _notice(request, c, 413, "That order is too big", "Please order fewer items.")
    if not same_site(request, c):
        log.warning("order page: cross-site post refused")
        return _notice(request, c, 403, "This order was not sent from the order page",
                       "Open your order link again and press Place order there.")
    link = _read(request, c, token, receipt=False)
    if isinstance(link, Response):
        return link
    if not limits.links.allow(link.nonce):
        return _notice(request, c, 429, "Too many tries",
                       "Please wait a minute, then press Place order again.")
    form = await request.form(max_fields=MAX_FIELDS, max_files=0)
    if not hmac.compare_digest(str(form.get("k") or "").encode(),
                               form_key(c.settings, link).encode()):
        return _notice(request, c, 403, "This order was not sent from the order page",
                       "Open your order link again and press Place order there.")
    done = f"/o/{token}?placed=1"
    if c.orders.get_by_source(link.source_id) is not None:   # double tap / resubmit
        return RedirectResponse(done, status_code=303)
    quantities, values, errors = _parse(c, form)
    if errors:
        return _menu_page(request, c, token, link, values=values, quantities=quantities,
                          errors=errors, status_code=422)
    req = WebOrderRequest(link=link, quantities=quantities,
                          name=clean_name(values["name"]) or "",
                          phone=normalize_np_phone(values["phone"]) or "",
                          address=clean_address(values["address"]) or "",
                          note=clean_note(values["note"]) if values["note"].strip() else None,
                          method=PaymentMethod(values["method"]))
    try:
        async with user_lock(link.channel, link.user_id):
            _order, created, msgs = await c.engine.place_web_order(req)
            if created and msgs:
                try:
                    await c.notifier.send(link.channel, link.user_id, msgs)
                except Exception:
                    log.exception("could not send the receipt for a web order")
    except WebOrderError as exc:
        return _menu_page(request, c, token, link, values=values, quantities=quantities,
                          errors={k: _plain(v) for k, v in exc.errors.items()},
                          status_code=422)
    return RedirectResponse(done, status_code=303)

