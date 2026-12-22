"""Web store: the public shop at "/" (search, Food and Liquor, cart, checkout, tracking).

Pages are rendered here; /static/store/store.js adds the cart (kept in the browser's
localStorage), instant search, the product sheet and the age check. Everything that costs money
is decided on the server: /api/store/quote re-prices a cart from the menu, and POST /checkout
re-checks and re-prices it again before the order is created (app/core/store.py).

Reachable through the tunnel (TunnelGuardMiddleware lists these paths). Guards on the one form
that changes data (POST /checkout) and the two small ones (order lookup, "I have paid"):
same-site Origin/Referer, a signed form token, a hidden honeypot field, per-address and
per-phone rate limits, item-code validation and quantity caps.
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app import __version__
from app.container import Container
from app.contracts import OrderStatus, OrderView, PaymentMethod, PaymentStatus
from app.core import clock, text
from app.core.accounts import COOKIE, Account, AccountService
from app.core.cart import MAX_LINES, MAX_QTY
from app.core.liquor import liquor_state
from app.core.menu import Category, MenuItem
from app.core.offers import offer_badges
from app.core.orders import is_unpaid_awaiting
from app.core.slots import delivery_slots
from app.core.store import (
    MAX_LANDMARK,
    Checkout,
    StoreError,
    StoreService,
    make_form_token,
    parse_cart,
    read_form_token,
    track_path,
    track_token,
    verify_track_token,
    visible,
)
from app.core.validators import (
    clean_address,
    clean_name,
    clean_note,
    normalize_np_phone,
)
from app.core.weborder import SlidingWindowLimiter
from app.payments.base import pay_link
from app.web.deps import get_container
from app.web.order_routes import client_address, same_site
from app.web.public_routes import (
    PAYMENT_LABELS,
    _base_url,
    _first_sentence,
    faq_answer,
    open_state,
    whatsapp_order_url,
)

log = logging.getLogger(__name__)

ContainerDep = Annotated[Container, Depends(get_container)]
router = APIRouter()

STATIC_STORE = Path(__file__).resolve().parents[1] / "static" / "store"
MAX_FORM_BYTES = 8_000
BROWSE_CACHE = "public, max-age=60"
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
SECURITY = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
            "Content-Security-Policy": CSP,
            # same-origin: posts keep their Origin header for the same-site check
            "Referrer-Policy": "same-origin"}
PRIVATE = {**SECURITY, "Cache-Control": "no-store"}
PUBLIC = {**SECURITY, "Cache-Control": BROWSE_CACHE}

# placeholder art per category (an SVG <symbol> in store_base.html), chosen by id, then words
ART_BY_ID = {"momo": "momo", "noodles": "bowl", "thakali": "thali", "grill": "skewer",
             "drinks": "glass", "beer": "beer", "spirits": "spirit", "wine": "wine"}
ART_WORDS = [("momo", "momo"), ("dumpling", "momo"), ("chow", "bowl"), ("noodle", "bowl"),
             ("thukpa", "bowl"), ("soup", "bowl"), ("thakali", "thali"), ("khana", "thali"),
             ("set", "thali"), ("sekuwa", "skewer"), ("grill", "skewer"), ("bbq", "skewer"),
             ("drink", "glass"), ("juice", "glass"), ("tea", "glass"), ("beer", "beer"),
             ("wine", "wine"), ("whisky", "spirit"), ("rum", "spirit"), ("vodka", "spirit"),
             ("gin", "spirit")]
STATUS_STEPS = [("placed", "Placed"), ("confirmed", "Confirmed"), ("preparing", "Cooking"),
                ("on_the_way", "On the way"), ("delivered", "Delivered")]
_STEP_OF = {OrderStatus.AWAITING_PAYMENT: 0, OrderStatus.CONFIRMED: 1,
            OrderStatus.PREPARING: 2, OrderStatus.READY: 2,
            OrderStatus.OUT_FOR_DELIVERY: 3, OrderStatus.DELIVERED: 4}
STATUS_TEXT = {
    OrderStatus.AWAITING_PAYMENT: "Waiting for payment",
    OrderStatus.CONFIRMED: "The kitchen has your order",
    OrderStatus.PREPARING: "Being cooked",
    OrderStatus.READY: "Packed, waiting for the rider",
    OrderStatus.OUT_FOR_DELIVERY: "On the way to you",
    OrderStatus.DELIVERED: "Delivered. Enjoy!",
    OrderStatus.CANCELLED: "Cancelled",
}


@dataclass
class _Limits:
    pages: SlidingWindowLimiter
    quotes: SlidingWindowLimiter
    posts: SlidingWindowLimiter
    phones: SlidingWindowLimiter
    lookups: SlidingWindowLimiter
    codes: SlidingWindowLimiter         # login codes asked for, per address (10 minutes)
    logins: SlidingWindowLimiter        # login code attempts, per address (10 minutes)


def _limits(c: Container) -> _Limits:
    limits = getattr(c, "_store_limits", None)
    if limits is None:
        limits = _Limits(SlidingWindowLimiter(120), SlidingWindowLimiter(60),
                         SlidingWindowLimiter(10),
                         SlidingWindowLimiter(c.settings.store_max_orders_per_phone_hour, 3600),
                         SlidingWindowLimiter(10), SlidingWindowLimiter(8, 600),
                         SlidingWindowLimiter(20, 600))
        object.__setattr__(c, "_store_limits", limits)
    return limits


def _store(c: Container) -> StoreService:
    if c.store is None:     # containers built by hand in tests
        object.__setattr__(c, "store", StoreService(settings=c.settings, orders=c.orders,
                                                    payments=c.payments, notifier=c.notifier))
    assert c.store is not None
    return c.store


def _accounts(c: Container) -> AccountService:
    if c.accounts is None:  # containers built by hand in tests
        object.__setattr__(c, "accounts", AccountService(settings=c.settings,
                                                         session_factory=c.session_factory))
    assert c.accounts is not None
    return c.accounts


def current_account(request: Request, c: Container) -> Account | None:
    cookie = request.cookies.get(COOKIE)
    return _accounts(c).account(cookie) if cookie else None


def greeting(now: Any, tz: str) -> str:
    hour = clock.to_local(now, tz).hour
    if 4 <= hour < 12:
        return "Good morning"
    if 12 <= hour < 17:
        return "Good afternoon"
    return "Good evening"


_asset_cache: dict[str, str] = {}


def asset_version() -> str:
    """Changes whenever store.css / store.js change, so browsers fetch the new files."""
    if "v" not in _asset_cache:
        h = hashlib.sha1(__version__.encode())
        for name in ("store.css", "store.js", "sw.js"):
            p = STATIC_STORE / name
            if p.exists():
                h.update(p.read_bytes())
        _asset_cache["v"] = h.hexdigest()[:10]
    return _asset_cache["v"]


# ---------------------------------------------------------------- shared page data

def art_for(cat: Category | None, item: MenuItem | None = None) -> str:
    if cat is not None and cat.id in ART_BY_ID:
        return ART_BY_ID[cat.id]
    words = " ".join(filter(None, [cat.id if cat else "", cat.title if cat else "",
                                   item.name if item else ""])).lower()
    for word, art in ART_WORDS:
        if word in words:
            return art
    if (cat and cat.is_liquor) or (item and item.is_liquor):
        return "spirit"
    return "bowl"


@dataclass(frozen=True, slots=True)
class Card:
    item: MenuItem
    category: Category
    art: str
    blocked: str          # "" = can be added now
    offer: str = ""       # "10% off", "Buy 2 get 1" (data/offers.yaml), "" = none

    @property
    def search_text(self) -> str:
        i = self.item
        return " ".join([i.name, i.size, i.description, " ".join(i.tags), self.category.title,
                         " ".join(i.aliases), i.section]).lower()


def _sections(c: Container) -> dict[str, list[tuple[Category, list[Card]]]]:
    s = c.settings
    now = clock.utcnow()
    liquor = liquor_state(now, s)
    offers = _store(c).offers
    today = clock.to_local(now, s.timezone).date()
    out: dict[str, list[tuple[Category, list[Card]]]] = {"food": [], "liquor": []}
    for cat in c.menu.available_categories():
        cards = []
        for item in c.menu.available_items(cat.id):
            if not visible(item, s):
                continue
            blocked = liquor.note if item.is_liquor and not liquor.sellable else ""
            cards.append(Card(item, cat, art_for(cat, item), blocked,
                              offer_badges(offers, item, today)))
        if cards:
            out[cat.section].append((cat, cards))
    return out


def _all_cards(sections: dict[str, list[tuple[Category, list[Card]]]]) -> list[Card]:
    return [card for groups in sections.values() for _cat, cards in groups for card in cards]


def _catalogue(c: Container, cards: list[Card]) -> str:
    """Item data for store.js (names and prices for display; the server re-prices)."""
    s = c.settings
    liquor = liquor_state(clock.utcnow(), s)
    data = {
        "items": {card.item.code: {
            "n": card.item.name, "p": card.item.price, "s": card.item.size,
            "d": card.item.description, "c": card.category.title, "a": card.art,
            "img": f"/static/menu/{card.item.image}" if card.item.image else "",
            "v": card.item.veg, "l": card.item.is_liquor, "abv": card.item.abv,
            "t": list(card.item.tags), "b": card.blocked, "o": card.offer}
            for card in cards},
        "min": s.min_order_npr, "fee": s.delivery_fee_npr, "free": s.free_delivery_above_npr,
        "maxQty": MAX_QTY, "maxLines": MAX_LINES,
        "liquor": {"on": liquor.enabled, "ok": liquor.sellable, "note": liquor.note,
                   "age": s.liquor_min_age},
        "ordering": s.web_store_enabled,
    }
    # JSON inside <script type="application/json">: "</" must never close the tag
    return json.dumps(data, separators=(",", ":")).replace("</", "<\\/")


def _ctx(request: Request, c: Container, page: str, **extra: Any) -> dict[str, Any]:
    s = c.settings
    sections = extra.pop("sections", None) or _sections(c)
    cards = _all_cards(sections)
    liquor = liquor_state(clock.utcnow(), s)
    base = _base_url(c, request)
    phone = s.kitchen_phone.strip() or None
    return {
        "kitchen_name": s.kitchen_name,
        "tagline": s.kitchen_tagline.strip(),
        "page": page,
        "state": open_state(c),
        "money": text.money,
        "sections": sections,
        "has_liquor": bool(sections["liquor"]),
        "liquor": liquor,
        "ordering": s.web_store_enabled,
        "order_url": whatsapp_order_url(c),
        "chat_url": (whatsapp_order_url(c) or "").replace("?text=hi", "") or None,
        "kitchen_phone": phone,
        "catalogue": _catalogue(c, cards),
        "fee": s.delivery_fee_npr,
        "free_above": s.free_delivery_above_npr,
        "min_order": s.min_order_npr,
        "asset_v": asset_version(),
        "page_url": base + request.url.path,
        "greeting": greeting(clock.utcnow(), s.timezone),
        "offers": _store(c).live_offers(),
        "account": None,
        "test_login": _accounts(c).test_mode,
        "og_image": base + "/static/og.png",
        "q": "",
        **extra,
    }


def _render(request: Request, c: Container, template: str, ctx: dict[str, Any], *,
            headers: dict[str, str] | None = None, status_code: int = 200) -> Response:
    return c.templates.TemplateResponse(request, template, ctx, status_code=status_code,
                                        headers=headers or PUBLIC)


def _too_many(request: Request, c: Container, what: str) -> Response:
    return _render(request, c, "store_message.html", _ctx(
        request, c, "message", title="Too many requests",
        message=f"Please wait a minute, then {what} again."), headers=PRIVATE, status_code=429)


def _guard_page(request: Request, c: Container) -> Response | None:
    if not _limits(c).pages.allow(client_address(request)):
        return _too_many(request, c, "reload the page")
    return None


# ---------------------------------------------------------------- browse

@router.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def home(request: Request, c: ContainerDep) -> Response:
    if (blocked := _guard_page(request, c)) is not None:
        return blocked
    sections = _sections(c)
    popular = [card for card in _all_cards({"food": sections["food"], "liquor": []})
               if card.item.popular][:8]
    return _render(request, c, "store_home.html", _ctx(
        request, c, "home", sections=sections, popular=popular,
        area=_first_sentence(faq_answer(c.faq_text, "Delivery area")),
        delivery_time=_first_sentence(faq_answer(c.faq_text, "Delivery time")),
        payments=[PAYMENT_LABELS[m] for m in c.payments.available_methods()
                  if m in PAYMENT_LABELS]))


@router.get("/shop/{section}", include_in_schema=False)
async def section_page(section: str, request: Request, c: ContainerDep) -> Response:
    if (blocked := _guard_page(request, c)) is not None:
        return blocked
    sections = _sections(c)
    if section not in sections or not sections[section]:
        raise HTTPException(status_code=404)
    # ?c=<category id> opens one category like a restaurant page; anything else shows them all
    cat_id = request.query_params.get("c", "")
    shown = [g for g in sections[section] if g[0].id == cat_id] or sections[section]
    return _render(request, c, "store_section.html", _ctx(
        request, c, f"shop-{section}", sections=sections, section=section, shown=shown,
        one=len(shown) == 1 and bool(cat_id),
        area=_first_sentence(faq_answer(c.faq_text, "Delivery area"))))


FILTERS = {"": "All", "under500": "Under Rs 500", "veg": "Veg", "offers": "Offers"}


def _filter_ok(card: Card, f: str) -> bool:
    if f == "under500":
        return card.item.price < 500
    if f == "offers":
        return bool(card.offer)
    if f == "veg":
        return card.item.veg and not card.item.is_liquor
    return True


@router.get("/search", include_in_schema=False)
async def search(request: Request, c: ContainerDep, q: str = "", f: str = "") -> Response:
    if (blocked := _guard_page(request, c)) is not None:
        return blocked
    q = " ".join(q.split())[:60]
    f = f if f in FILTERS else ""
    sections = _sections(c)
    cards = _all_cards(sections)
    found = {i.code for i in c.menu.find(q)} if q else {card.item.code for card in cards}
    found = {card.item.code for card in cards if card.item.code in found and _filter_ok(card, f)}
    return _render(request, c, "store_search.html", _ctx(
        request, c, "search", sections=sections, q=q, cards=cards, found=found,
        filters=FILTERS, active_filter=f,
        found_count=sum(1 for card in cards if card.item.code in found)))


@router.get("/p/{code}", include_in_schema=False)
async def product(code: str, request: Request, c: ContainerDep) -> Response:
    if (blocked := _guard_page(request, c)) is not None:
        return blocked
    sections = _sections(c)
    card = next((cd for cd in _all_cards(sections) if cd.item.code == code), None)
    if card is None:
        raise HTTPException(status_code=404)
    related = [cd for cat, cds in sections[card.item.section] if cat.id == card.category.id
               for cd in cds if cd.item.code != code][:4]
    return _render(request, c, "store_product.html", _ctx(
        request, c, "product", sections=sections, product=card, related=related))


# ---------------------------------------------------------------- cart and quote

@router.get("/cart", include_in_schema=False)
async def cart_page(request: Request, c: ContainerDep) -> Response:
    if not c.settings.web_store_enabled:
        return RedirectResponse("/", status_code=303)
    return _render(request, c, "store_cart.html", _ctx(request, c, "cart"), headers=PRIVATE)


@router.get("/api/store/quote", include_in_schema=False)
async def quote_api(request: Request, c: ContainerDep, items: str = "") -> Response:
    if not _limits(c).quotes.allow(client_address(request)):
        return JSONResponse({"error": "too_many"}, status_code=429, headers=PRIVATE)
    quantities, ok = parse_cart(items)
    q = _store(c).quote(quantities)
    body = q.as_json()
    body["methods"] = [{"id": m.value, "label": PAYMENT_LABELS[m]}
                       for m in c.payments.available_methods() if m in PAYMENT_LABELS]
    body["cart_ok"] = ok
    return JSONResponse(body, headers=PRIVATE)


# ---------------------------------------------------------------- checkout

def _checkout_page(request: Request, c: Container, *, values: dict[str, str] | None = None,
                   errors: dict[str, str] | None = None, status_code: int = 200,
                   account: Account | None = None) -> Response:
    s = c.settings
    methods = [m for m in c.payments.available_methods() if m in PAYMENT_LABELS]
    values = values or {}
    if account is not None and not values.get("phone"):
        first = account.addresses[0] if account.addresses else None
        values.update({"name": values.get("name") or account.name, "phone": account.phone,
                       "address": values.get("address") or (first.address if first else ""),
                       "landmark": values.get("landmark") or (first.landmark if first else "")})
    values.setdefault("method", (PaymentMethod.COD if PaymentMethod.COD in methods
                                 else methods[0] if methods else PaymentMethod.COD).value)
    return _render(request, c, "store_checkout.html", _ctx(
        request, c, "checkout", form_token=make_form_token(s, clock.utcnow()),
        methods=[(m.value, PAYMENT_LABELS[m]) for m in methods], values=values,
        errors=errors or {}, max_landmark=MAX_LANDMARK, account=account,
        slots=delivery_slots(clock.utcnow(), s)), headers=PRIVATE,
        status_code=status_code)


@router.get("/checkout", include_in_schema=False)
async def checkout_page(request: Request, c: ContainerDep) -> Response:
    if not c.settings.web_store_enabled:
        return RedirectResponse("/", status_code=303)
    return _checkout_page(request, c, account=current_account(request, c))


def _form_values(form: Any) -> dict[str, str]:
    keys = ("name", "phone", "address", "landmark", "note", "method", "cart", "age", "slot",
            "when")
    return {k: str(form.get(k) or "")[:1200 if k == "cart" else 400] for k in keys}


@router.post("/checkout", include_in_schema=False)
async def place_order(request: Request, c: ContainerDep,
                      background: BackgroundTasks) -> Response:
    s = c.settings
    if not s.web_store_enabled:
        raise HTTPException(status_code=404)
    limits = _limits(c)
    if not limits.posts.allow(client_address(request)):
        return _too_many(request, c, "press Place order")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_FORM_BYTES:
        raise HTTPException(status_code=413)
    if not same_site(request, c):
        log.warning("store checkout: cross-site post refused")
        return _render(request, c, "store_message.html", _ctx(
            request, c, "message", title="This order was not sent from our checkout",
            message="Open the checkout page again and press Place order there."),
            headers=PRIVATE, status_code=403)
    form = await request.form(max_fields=20, max_files=0)
    values = _form_values(form)
    account = current_account(request, c)
    if str(form.get("website") or "").strip():          # honeypot: people never fill it
        log.warning("store checkout: honeypot field filled, order refused")
        return _checkout_page(request, c, values=values, status_code=400, account=account,
                              errors={"form": "The order could not be placed. Please try "
                                              "again."})
    nonce = read_form_token(s, str(form.get("k") or ""), clock.utcnow())
    if nonce is None:
        return _checkout_page(request, c, values=values, status_code=400, account=account,
                              errors={"form": "This checkout page was open too long. Check "
                                              "your details and press Place order again."})
    quantities, cart_ok = parse_cart(values["cart"])
    errors: dict[str, str] = {}
    if not cart_ok:
        errors["form"] = (f"Your cart has a problem. At most {MAX_QTY} of one item and "
                          f"{MAX_LINES} different items per order.")
    name = clean_name(values["name"])
    phone = normalize_np_phone(values["phone"])
    address = clean_address(values["address"])
    landmark = " ".join(values["landmark"].split())[:MAX_LANDMARK]
    if name is None:
        errors["name"] = "Type your name (letters only)."
    if phone is None:
        errors["phone"] = "Type a Nepali mobile number, like 98XXXXXXXX."
    if address is None:
        errors["address"] = "Type the full address: area, street, house (8 characters or more)."
    try:
        method = PaymentMethod(values["method"])
    except ValueError:
        method = None
        errors["method"] = "Choose how you will pay."
    if errors:
        return _checkout_page(request, c, values=values, errors=errors, status_code=422,
                              account=account)
    assert name and phone and address and method
    # only placed orders count against the phone: refused tries (minimum, age box) do not
    if not limits.phones.has_room(phone):
        return _too_many(request, c, "place the order")
    co = Checkout(nonce=nonce, quantities=quantities, name=name, phone=phone,
                  address=address, landmark=landmark,
                  note=clean_note(values["note"]) if values["note"].strip() else None,
                  method=method, age_confirmed=values["age"] == "yes",
                  slot=values["slot"] if values["when"] == "later" else "asap")
    store = _store(c)
    try:
        order, created = await store.place(co)
    except StoreError as exc:
        return _checkout_page(request, c, values=values, errors=exc.errors, status_code=422,
                              account=account)
    if created:
        limits.phones.allow(phone)
        background.add_task(store.notify_placed, order)
        if account is not None and phone == account.phone:
            accounts = _accounts(c)
            if not account.name:
                accounts.set_name(account.customer_id, name)
            accounts.add_address(account.customer_id, address, landmark)
    return RedirectResponse(track_path(s, order.order_ref) + "&placed=1", status_code=303)


# ---------------------------------------------------------------- tracking

def _timeline(order: OrderView, tz: str) -> list[dict[str, Any]]:
    current = _STEP_OF.get(order.status, -1)
    when = {0: order.created_at, 1: order.confirmed_at}
    steps = []
    for i, (key, label) in enumerate(STATUS_STEPS):
        at = when.get(i)
        steps.append({"key": key, "label": label,
                      "state": "done" if i < current or (i == current and i == 4)
                      else "now" if i == current else "todo",
                      "time": clock.format_time(clock.to_local(at, tz).time())
                      if at and i <= current else ""})
    return steps


def _track_ctx(request: Request, c: Container, order: OrderView, placed: bool) -> dict:
    s = c.settings
    awaiting = is_unpaid_awaiting(order)
    pay_url = None
    if awaiting and order.payment_method in (PaymentMethod.ESEWA, PaymentMethod.KHALTI):
        pay_url = pay_link(s, order.payment_method, order.order_ref)
    final = order.status in (OrderStatus.DELIVERED, OrderStatus.CANCELLED)
    steps = _timeline(order, s.timezone)
    return _ctx(request, c, "track", order=order, placed=placed, steps=steps,
                status_text=STATUS_TEXT.get(order.status, order.status.value),
                cancelled=order.status is OrderStatus.CANCELLED,
                awaiting=awaiting, pay_url=pay_url,
                fonepay=awaiting and order.payment_method is PaymentMethod.FONEPAY,
                method=PAYMENT_LABELS.get(order.payment_method, order.payment_method.value),
                paid=order.payment_status is PaymentStatus.PAID,
                cod=order.payment_method is PaymentMethod.COD,
                refresh=0 if final else 20,
                track_url=track_path(s, order.order_ref),
                token=track_token(s, order.order_ref),
                min_age=s.liquor_min_age,
                deliver_at=clock.format_time(clock.to_local(order.deliver_at, s.timezone).time())
                if order.deliver_at else "")


@router.get("/track/{order_ref}", include_in_schema=False)
async def track(order_ref: str, request: Request, c: ContainerDep,
                t: str | None = None, placed: str | None = None) -> Response:
    if (blocked := _guard_page(request, c)) is not None:
        return blocked
    order = c.orders.get_by_ref(order_ref) if verify_track_token(c.settings, order_ref, t) \
        else None
    if order is None:
        return _render(request, c, "store_message.html", _ctx(
            request, c, "message", title="We could not find this order",
            message="Check the link, or look it up on the Orders page with your order "
                    "number and phone."), headers=PRIVATE, status_code=404)
    headers = {**PRIVATE, "Referrer-Policy": "no-referrer"}
    return _render(request, c, "store_track.html",
                   _track_ctx(request, c, order, placed == "1"), headers=headers)


@router.post("/track/{order_ref}/paid", include_in_schema=False)
async def claim_paid(order_ref: str, request: Request, c: ContainerDep,
                     t: str | None = None) -> Response:
    if not _limits(c).lookups.allow(client_address(request)):
        return _too_many(request, c, "press I have paid")
    if not same_site(request, c) or not verify_track_token(c.settings, order_ref, t):
        raise HTTPException(status_code=403)
    order = c.orders.get_by_ref(order_ref)
    if order is None:
        raise HTTPException(status_code=404)
    if order.payment_method is PaymentMethod.FONEPAY and is_unpaid_awaiting(order):
        c.orders.set_payment_claimed(order.id)
        log.info("web order %s: customer says Fonepay paid", order.order_ref)
    return RedirectResponse(track_path(c.settings, order_ref), status_code=303)


# ---------------------------------------------------------------- orders and profile

@dataclass(frozen=True, slots=True)
class OrderRow:
    order: OrderView
    url: str
    status: str
    when: str
    final: bool


def _order_rows(c: Container, account: Account) -> list[OrderRow]:
    s = c.settings
    rows = []
    for o in c.orders.list_for_phone(account.phone):
        local = clock.to_local(o.created_at, s.timezone)
        rows.append(OrderRow(o, track_path(s, o.order_ref),
                             STATUS_TEXT.get(o.status, o.status.value),
                             f"{local:%d %b}, {clock.format_time(local.time())}",
                             o.status in (OrderStatus.DELIVERED, OrderStatus.CANCELLED)))
    return rows


@router.get("/orders", include_in_schema=False)
async def orders_page(request: Request, c: ContainerDep) -> Response:
    account = current_account(request, c)
    rows = _order_rows(c, account) if account else []
    return _render(request, c, "store_orders.html", _ctx(
        request, c, "orders", values={}, errors={}, account=account, rows=rows,
        refresh=20 if any(not r.final for r in rows) else 0), headers=PRIVATE)


@router.post("/orders/lookup", include_in_schema=False)
async def lookup(request: Request, c: ContainerDep) -> Response:
    if not _limits(c).lookups.allow(client_address(request)):
        return _too_many(request, c, "look up your order")
    if not same_site(request, c):
        raise HTTPException(status_code=403)
    form = await request.form(max_fields=5, max_files=0)
    ref = "".join(str(form.get("ref") or "").split()).upper()[:24]
    phone = normalize_np_phone(str(form.get("phone") or "")[:30])
    order = c.orders.get_by_ref(ref) if ref and phone else None
    if order is None or order.phone != phone:
        return _render(request, c, "store_orders.html", _ctx(
            request, c, "orders", values={"ref": ref, "phone": str(form.get("phone") or "")},
            errors={"lookup": "No order found with that number and phone. Check both and "
                              "try again."}), headers=PRIVATE, status_code=404)
    return RedirectResponse(track_path(c.settings, order.order_ref), status_code=303)


@router.get("/profile", include_in_schema=False)
async def profile(request: Request, c: ContainerDep, saved: str = "") -> Response:
    return _render(request, c, "store_profile.html", _ctx(
        request, c, "profile", account=current_account(request, c), saved=saved,
        errors={}, values={}), headers=PRIVATE)


async def _signed_in_post(request: Request, c: Container) -> tuple[Account, Any]:
    if not _limits(c).pages.allow(client_address(request)):
        raise HTTPException(status_code=429)
    if not same_site(request, c):
        raise HTTPException(status_code=403)
    account = current_account(request, c)
    if account is None:
        raise HTTPException(status_code=401)
    return account, await request.form(max_fields=8, max_files=0)


@router.post("/profile/name", include_in_schema=False)
async def profile_name(request: Request, c: ContainerDep) -> Response:
    account, form = await _signed_in_post(request, c)
    name = clean_name(str(form.get("name") or "")[:80])
    if name is None:
        return _render(request, c, "store_profile.html", _ctx(
            request, c, "profile", account=account, saved="",
            errors={"name": "Type your name (letters only)."},
            values={"name": str(form.get("name") or "")[:80]}),
            headers=PRIVATE, status_code=422)
    _accounts(c).set_name(account.customer_id, name)
    return RedirectResponse("/profile?saved=name", status_code=303)


@router.post("/profile/addresses", include_in_schema=False)
async def profile_add_address(request: Request, c: ContainerDep) -> Response:
    account, form = await _signed_in_post(request, c)
    address = clean_address(str(form.get("address") or "")[:400])
    landmark = " ".join(str(form.get("landmark") or "").split())[:MAX_LANDMARK]
    label = " ".join(str(form.get("label") or "").split())[:30]
    error = ""
    if address is None:
        error = "Type the full address: area, street, house (8 characters or more)."
    elif not _accounts(c).add_address(account.customer_id, address, landmark, label):
        error = "You can save up to 5 addresses. Delete one first."
    if error:
        return _render(request, c, "store_profile.html", _ctx(
            request, c, "profile", account=account, saved="", errors={"address": error},
            values={"address": str(form.get("address") or "")[:400], "landmark": landmark,
                    "label": label}), headers=PRIVATE, status_code=422)
    return RedirectResponse("/profile?saved=address", status_code=303)


@router.post("/profile/addresses/{address_id}/delete", include_in_schema=False)
async def profile_delete_address(address_id: int, request: Request,
                                 c: ContainerDep) -> Response:
    account, _form = await _signed_in_post(request, c)
    _accounts(c).delete_address(account.customer_id, address_id)
    return RedirectResponse("/profile?saved=deleted", status_code=303)


# ---------------------------------------------------------------- login (phone + code)

_NEXT_OK = ("/", "/checkout", "/cart", "/orders", "/profile")


def _safe_next(value: str) -> str:
    return value if value in _NEXT_OK else "/profile"


def _login_page(request: Request, c: Container, *, step: str, phone: str = "",
                next_url: str = "/profile", error: str = "", status_code: int = 200,
                sent: bool = False, closed: bool = False) -> Response:
    accounts = _accounts(c)
    # the test code is shown only on the code step, i.e. after an allowed number was typed
    hint = accounts.test_mode and step == "code" and accounts.login_allowed(phone)
    return _render(request, c, "store_login.html", _ctx(
        request, c, "login", step=step, phone=phone, next_url=_safe_next(next_url),
        error=error, sent=sent, closed=closed,
        test_code=c.settings.test_otp_code if hint else "",
        code_len=len(c.settings.test_otp_code) if accounts.test_mode else 6),
        headers=PRIVATE, status_code=status_code)


def _login_closed(request: Request, c: Container, next_url: str) -> Response:
    return _login_page(request, c, step="phone", next_url=next_url, closed=True,
                       status_code=403)


@router.get("/login", include_in_schema=False)
async def login_page(request: Request, c: ContainerDep, next: str = "/profile") -> Response:
    if current_account(request, c) is not None:
        return RedirectResponse(_safe_next(next), status_code=303)
    return _login_page(request, c, step="phone", next_url=next)


@router.post("/login", include_in_schema=False)
async def login_send_code(request: Request, c: ContainerDep) -> Response:
    if not same_site(request, c):
        raise HTTPException(status_code=403)
    form = await request.form(max_fields=5, max_files=0)
    raw = str(form.get("phone") or "")[:30]
    next_url = str(form.get("next") or "")[:40]
    phone = normalize_np_phone(raw)
    if phone is None:
        return _login_page(request, c, step="phone", phone=raw, next_url=next_url,
                           error="Type a Nepali mobile number, like 98XXXXXXXX.",
                           status_code=422)
    if not _limits(c).codes.allow(client_address(request)):
        return _login_page(request, c, step="phone", phone=raw, next_url=next_url,
                           error="Too many codes asked from this connection. Wait a few "
                                 "minutes and try again.", status_code=429)
    result = await _accounts(c).request_code(phone)
    if result.closed:
        return _login_closed(request, c, next_url)
    if not result.ok:
        return _login_page(request, c, step="phone", phone=raw, next_url=next_url,
                           error=result.error, status_code=429)
    return _login_page(request, c, step="code", phone=phone, next_url=next_url, sent=True)


@router.post("/login/verify", include_in_schema=False)
async def login_verify(request: Request, c: ContainerDep) -> Response:
    if not same_site(request, c):
        raise HTTPException(status_code=403)
    form = await request.form(max_fields=5, max_files=0)
    phone = normalize_np_phone(str(form.get("phone") or "")[:30])
    next_url = str(form.get("next") or "")[:40]
    code = str(form.get("code") or "")[:20]
    if phone is None:
        return _login_page(request, c, step="phone", next_url=next_url,
                           error="Type your mobile number again.", status_code=422)
    if not _limits(c).logins.allow(client_address(request)):
        return _login_page(request, c, step="code", phone=phone, next_url=next_url,
                           error="Too many tries from this connection. Wait a few minutes.",
                           status_code=429)
    accounts = _accounts(c)
    result = accounts.verify_code(phone, code)
    if result.closed:
        return _login_closed(request, c, next_url)
    if result.customer_id is None:
        return _login_page(request, c, step="phone" if result.locked else "code",
                           phone=phone, next_url=next_url, error=result.error,
                           status_code=429 if result.locked else 422)
    response = RedirectResponse(_safe_next(next_url), status_code=303)
    s = c.settings
    response.set_cookie(COOKIE, accounts.start_session(result.customer_id),
                        max_age=s.customer_session_days * 86400, httponly=True,
                        samesite="lax", path="/",
                        secure=s.app_env == "prod" or s.public_base_url.startswith("https://"))
    log.info("web customer %s logged in", result.customer_id)
    return response


@router.post("/logout", include_in_schema=False)
async def logout(request: Request, c: ContainerDep) -> Response:
    if not same_site(request, c):
        raise HTTPException(status_code=403)
    _accounts(c).end_session(request.cookies.get(COOKIE))
    response = RedirectResponse("/profile", status_code=303)
    response.delete_cookie(COOKIE, path="/")
    return response


# ---------------------------------------------------------------- PWA

@router.get("/manifest.webmanifest", include_in_schema=False)
async def manifest(c: ContainerDep) -> Response:
    s = c.settings
    data = {
        "name": s.kitchen_name, "short_name": s.kitchen_name[:12],
        "description": s.kitchen_tagline.strip() or "Order food for delivery",
        "start_url": "/?source=app", "scope": "/", "display": "standalone",
        "background_color": "#efe3d0", "theme_color": "#a9481f", "lang": "en",
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512",
             "type": "image/png", "purpose": "maskable"},
        ],
    }
    return Response(json.dumps(data), media_type="application/manifest+json",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/sw.js", include_in_schema=False)
async def service_worker() -> Response:
    """Served from the root so it may control the whole site (scope "/")."""
    body = (STATIC_STORE / "sw.js").read_text(encoding="utf-8")
    body = body.replace("__VERSION__", asset_version())
    return Response(body, media_type="text/javascript",
                    headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})
