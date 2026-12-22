"""Offers for the web store, defined in data/offers.yaml and applied on the server.

Three rule types:

* ``percent_off``: N % off every item of one menu category (``category: momo, percent: 10``).
* ``buy_x_get_y``: buy X of one item, get Y more of it free (``item: MOMO-VEG-STEAM, buy: 2,
  get: 1``): for every X + Y in the cart, Y are free.
* ``free_delivery_over``: no delivery charge when the items (after discounts) reach ``amount``.

Item offers never stack on the same cart line: each line gets the one offer that saves the
customer most. Every discount shows as its own line in the cart and on the ticket. The browser
never sends prices or discounts; ``apply_offers`` recomputes everything from the menu.

A broken offers file must not stop the shop: bad entries are skipped and logged (the doctor
lists them) and a missing file simply means no offers.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml

from app.core.menu import Menu, MenuItem

log = logging.getLogger(__name__)

Kind = Literal["percent_off", "buy_x_get_y", "free_delivery_over"]
KINDS: tuple[str, ...] = ("percent_off", "buy_x_get_y", "free_delivery_over")
_ID_RE = re.compile(r"^[a-z0-9_-]{2,30}$")
MAX_OFFERS = 12


@dataclass(frozen=True, slots=True)
class Offer:
    id: str
    title: str                 # <= 40 chars, the carousel card heading
    description: str           # <= 120 chars
    kind: Kind
    category: str = ""         # percent_off
    percent: int = 0           # percent_off, 1-90
    item: str = ""             # buy_x_get_y: item code
    buy: int = 0
    get: int = 0
    amount: int = 0            # free_delivery_over: items total in rupees
    starts: date | None = None
    ends: date | None = None   # last day, inclusive
    active: bool = True

    def live(self, today: date) -> bool:
        if not self.active:
            return False
        if self.starts and today < self.starts:
            return False
        return not (self.ends and today > self.ends)

    def covers(self, item: MenuItem) -> bool:
        """True when this offer can lower the price of `item` (for the card badge)."""
        if self.kind == "percent_off":
            return item.category_id == self.category
        if self.kind == "buy_x_get_y":
            return item.code == self.item
        return False

    @property
    def badge(self) -> str:
        """Short text for a product card: '10% off', 'Buy 2 get 1'."""
        if self.kind == "percent_off":
            return f"{self.percent}% off"
        if self.kind == "buy_x_get_y":
            return f"Buy {self.buy} get {self.get}"
        return "Free delivery"

    @property
    def free_label(self) -> str:
        """'Free delivery over Rs 1,200' (free_delivery_over offers)."""
        return f"Free delivery over Rs {self.amount:,}"


@dataclass(frozen=True, slots=True)
class Discount:
    offer_id: str
    label: str        # "10% off Momo", "Buy 2 get 1: Veg Steam Momo"
    amount: int       # rupees off (> 0)


@dataclass(frozen=True, slots=True)
class Applied:
    discounts: tuple[Discount, ...]
    free_delivery: Offer | None       # the offer that made delivery free, if any

    @property
    def total(self) -> int:
        return sum(d.amount for d in self.discounts)

    @property
    def note(self) -> str:
        """One line for the ticket / Excel ("" when nothing applied)."""
        parts = [f"{d.label} -{d.amount}" for d in self.discounts]
        if self.free_delivery is not None:
            parts.append(self.free_delivery.free_label)
        return "; ".join(parts)


NO_OFFERS = Applied(discounts=(), free_delivery=None)


# ---------------------------------------------------------------- loading

def _int(raw: dict[str, Any], key: str, lo: int, hi: int) -> int:
    value = raw.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
        raise ValueError(f"{key} must be a whole number from {lo} to {hi}")
    return value


def _date(raw: dict[str, Any], key: str) -> date | None:
    value = raw.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def parse_offer(raw: Any, menu: Menu | None = None) -> Offer:
    """One entry of offers.yaml -> Offer; ValueError with a plain reason when it is wrong."""
    if not isinstance(raw, dict):
        raise ValueError("each offer must be a mapping (id, title, type, ...)")
    oid = str(raw.get("id", "")).strip()
    if not _ID_RE.match(oid):
        raise ValueError(f"id {oid!r}: use 2-30 lower-case letters, digits, - or _")
    title = " ".join(str(raw.get("title", "")).split())
    if not 2 <= len(title) <= 40:
        raise ValueError(f"{oid}: title must be 2-40 characters")
    desc = " ".join(str(raw.get("description", "")).split())
    if len(desc) > 120:
        raise ValueError(f"{oid}: description is longer than 120 characters")
    kind = str(raw.get("type", "")).strip()
    if kind not in KINDS:
        raise ValueError(f"{oid}: type must be one of {', '.join(KINDS)}")
    fields: dict[str, Any] = {}
    if kind == "percent_off":
        cat = str(raw.get("category", "")).strip()
        if menu is not None and menu.get_category(cat) is None:
            raise ValueError(f"{oid}: category {cat!r} is not in menu.yaml")
        if not cat:
            raise ValueError(f"{oid}: percent_off needs a category")
        fields = {"category": cat, "percent": _int(raw, "percent", 1, 90)}
    elif kind == "buy_x_get_y":
        code = str(raw.get("item", "")).strip()
        if menu is not None and menu.get_item(code) is None:
            raise ValueError(f"{oid}: item {code!r} is not in menu.yaml")
        if not code:
            raise ValueError(f"{oid}: buy_x_get_y needs an item code")
        fields = {"item": code, "buy": _int(raw, "buy", 1, 10), "get": _int(raw, "get", 1, 10)}
    else:
        fields = {"amount": _int(raw, "amount", 1, 100_000)}
    active = raw.get("active", True)
    if not isinstance(active, bool):
        raise ValueError(f"{oid}: active must be true or false")
    try:
        starts, ends = _date(raw, "starts"), _date(raw, "ends")
    except ValueError as exc:
        raise ValueError(f"{oid}: dates must look like 2026-12-31") from exc
    return Offer(id=oid, title=title, description=desc, kind=kind,  # type: ignore[arg-type]
                 starts=starts, ends=ends, active=active, **fields)


def load_offers(path: Path | str, menu: Menu | None = None) -> tuple[list[Offer], list[str]]:
    """(offers, problems). Never raises: a bad file or entry is reported and skipped."""
    path = Path(path)
    if not path.exists():
        return [], []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        return [], [f"{path.name} could not be read: {exc}"]
    entries = data.get("offers") if isinstance(data, dict) else None
    if entries is None:
        return [], []
    if not isinstance(entries, list):
        return [], [f"{path.name}: 'offers' must be a list"]
    offers: list[Offer] = []
    problems: list[str] = []
    seen: set[str] = set()
    for raw in entries[:MAX_OFFERS]:
        try:
            offer = parse_offer(raw, menu)
        except ValueError as exc:
            problems.append(str(exc))
            continue
        if offer.id in seen:
            problems.append(f"{offer.id}: the same id is used twice")
            continue
        seen.add(offer.id)
        offers.append(offer)
    if len(entries) > MAX_OFFERS:
        problems.append(f"only the first {MAX_OFFERS} offers are used")
    for p in problems:
        log.warning("offers.yaml: %s", p)
    return offers, problems


# ---------------------------------------------------------------- applying

def _line_discount(offer: Offer, item: MenuItem, qty: int) -> int:
    if offer.kind == "percent_off" and item.category_id == offer.category:
        return item.price * qty * offer.percent // 100
    if offer.kind == "buy_x_get_y" and item.code == offer.item:
        return (qty // (offer.buy + offer.get)) * offer.get * item.price
    return 0


def _label(offer: Offer, item: MenuItem, menu: Menu | None) -> str:
    if offer.kind == "percent_off":
        cat = menu.get_category(offer.category) if menu is not None else None
        return f"{offer.percent}% off {cat.title if cat else offer.category}"
    return f"Buy {offer.buy} get {offer.get}: {item.name}"


def apply_offers(offers: list[Offer], lines: list[tuple[MenuItem, int]], today: date,
                 menu: Menu | None = None) -> tuple[Applied, int]:
    """Discounts for priced cart lines -> (applied, items total after discounts).

    Each line gets the single best item offer; equal discounts from one offer are merged into
    one cart line. Free delivery is decided on the total after discounts."""
    live = [o for o in offers if o.live(today)]
    per_offer: dict[str, tuple[Offer, int, list[MenuItem]]] = {}
    for item, qty in lines:
        best: tuple[int, Offer] | None = None
        for offer in live:
            off = _line_discount(offer, item, qty)
            if off > 0 and (best is None or off > best[0]):
                best = (off, offer)
        if best is not None:
            off, offer = best
            _o, total, items = per_offer.get(offer.id, (offer, 0, []))
            per_offer[offer.id] = (offer, total + off, [*items, item])
    discounts = [Discount(offer.id, _label(offer, items[0], menu), amount)
                 for offer, amount, items in per_offer.values()]
    subtotal = sum(item.price * qty for item, qty in lines)
    after = subtotal - sum(d.amount for d in discounts)
    free = next((o for o in sorted((o for o in live if o.kind == "free_delivery_over"),
                                   key=lambda o: o.amount)
                 if after >= o.amount), None)
    return Applied(discounts=tuple(discounts), free_delivery=free), after


def offer_badges(offers: list[Offer], item: MenuItem, today: date) -> str:
    """The badge for a product card: the first live offer that covers the item ("" = none)."""
    for offer in offers:
        if offer.live(today) and offer.covers(item):
            return offer.badge
    return ""


def next_free_delivery(offers: list[Offer], today: date) -> Offer | None:
    """The live free-delivery offer with the lowest threshold."""
    live = [o for o in offers if o.live(today) and o.kind == "free_delivery_over"]
    return min(live, key=lambda o: o.amount) if live else None
