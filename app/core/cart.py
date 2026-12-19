"""Shopping cart stored as JSON in the conversation session."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.config import Settings
    from app.core.menu import Menu, MenuItem

MAX_QTY = 20
MAX_LINES = 15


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


@dataclass(slots=True)
class Cart:
    lines: list[CartLine] = field(default_factory=list)

    @classmethod
    def from_json(cls, raw: str | None) -> Cart:
        raise NotImplementedError

    def to_json(self) -> str:
        raise NotImplementedError

    def add(self, code: str, qty: int) -> None:
        raise NotImplementedError

    def set_qty(self, code: str, qty: int) -> None:
        raise NotImplementedError

    def remove(self, code: str) -> None:
        raise NotImplementedError

    def clear(self) -> None:
        raise NotImplementedError

    def is_empty(self) -> bool:
        raise NotImplementedError

    def drop_unavailable(self, menu: Menu) -> list[str]:
        raise NotImplementedError

    def price(self, menu: Menu, settings: Settings) -> PricedCart:
        raise NotImplementedError


def delivery_fee(subtotal: int, settings: Settings) -> int:
    raise NotImplementedError
