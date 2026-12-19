"""Shopping cart stored as JSON in the conversation session."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.config import Settings
    from app.core.menu import Menu, MenuItem

MAX_QTY = 20
MAX_LINES = 15


class CartFullError(ValueError):
    """Raised when adding a new line to a cart that already has MAX_LINES lines."""


@dataclass(slots=True)
class CartLine:
    code: str
    qty: int


@dataclass(frozen=True, slots=True)
class PricedLine:
    item: MenuItem
    qty: int
    line_total: int


@dataclass(frozen=True, slots=True)
class PricedCart:
    lines: tuple[PricedLine, ...]
    subtotal: int
    delivery_fee: int
    total: int

    @property
    def item_count(self) -> int:
        return sum(line.qty for line in self.lines)


def _clamp(qty: int) -> int:
    return max(0, min(int(qty), MAX_QTY))


@dataclass(slots=True)
class Cart:
    lines: list[CartLine] = field(default_factory=list)

    @classmethod
    def from_json(cls, raw: str | None) -> Cart:
        """Tolerant: bad JSON or bad rows give an empty / partial cart, never an error."""
        cart = cls()
        if not raw:
            return cart
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return cart
        if not isinstance(data, list):
            return cart
        for row in data:
            if not isinstance(row, dict):
                continue
            code, qty = row.get("code"), row.get("qty")
            if isinstance(code, str) and isinstance(qty, int) and not isinstance(qty, bool):
                if qty > 0 and len(cart.lines) < MAX_LINES:
                    cart.lines.append(CartLine(code, _clamp(qty)))
        return cart

    def to_json(self) -> str:
        return json.dumps([{"code": ln.code, "qty": ln.qty} for ln in self.lines])

    def _find(self, code: str) -> CartLine | None:
        return next((ln for ln in self.lines if ln.code == code), None)

    def qty_of(self, code: str) -> int:
        line = self._find(code)
        return line.qty if line else 0

    def add(self, code: str, qty: int) -> None:
        """Merge with an existing line of the same code; clamp to MAX_QTY."""
        if qty <= 0:
            return
        line = self._find(code)
        if line is not None:
            line.qty = _clamp(line.qty + qty)
            return
        if len(self.lines) >= MAX_LINES:
            raise CartFullError(f"cart already has {MAX_LINES} different items")
        self.lines.append(CartLine(code, _clamp(qty)))

    def set_qty(self, code: str, qty: int) -> None:
        """Replace the quantity; 0 removes the line."""
        if qty <= 0:
            self.remove(code)
            return
        line = self._find(code)
        if line is None:
            self.add(code, qty)
        else:
            line.qty = _clamp(qty)

    def remove(self, code: str) -> None:
        self.lines = [ln for ln in self.lines if ln.code != code]

    def clear(self) -> None:
        self.lines = []

    def is_empty(self) -> bool:
        return not self.lines

    def drop_unavailable(self, menu: Menu) -> list[str]:
        """Remove lines whose item is gone or unavailable; return the removed codes."""
        removed: list[str] = []
        kept: list[CartLine] = []
        for ln in self.lines:
            item = menu.get_item(ln.code)
            if item is None or not item.available:
                removed.append(ln.code)
            else:
                kept.append(ln)
        self.lines = kept
        return removed

    def price(self, menu: Menu, settings: Settings) -> PricedCart:
        """Price with current menu prices; unknown codes are skipped."""
        priced: list[PricedLine] = []
        for ln in self.lines:
            item = menu.get_item(ln.code)
            if item is None:
                continue
            priced.append(PricedLine(item=item, qty=ln.qty, line_total=item.price * ln.qty))
        subtotal = sum(p.line_total for p in priced)
        fee = delivery_fee(subtotal, settings)
        return PricedCart(lines=tuple(priced), subtotal=subtotal, delivery_fee=fee,
                          total=subtotal + fee)


def delivery_fee(subtotal: int, settings: Settings) -> int:
    if subtotal <= 0:
        return 0
    free_above = settings.free_delivery_above_npr
    if free_above > 0 and subtotal >= free_above:
        return 0
    return settings.delivery_fee_npr
