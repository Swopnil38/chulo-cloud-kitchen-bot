"""Menu model loaded from data/menu.yaml (phase 0: minimal loader)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml


class MenuError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class MenuItem:
    code: str
    name: str
    category_id: str
    price: int
    description: str = ""
    aliases: tuple[str, ...] = ()
    available: bool = True
    veg: bool = False


@dataclass(frozen=True, slots=True)
class Category:
    id: str
    title: str
    items: tuple[MenuItem, ...]


class Menu:
    def __init__(self, currency: str, categories: tuple[Category, ...], version: str) -> None:
        self.currency = currency
        self.categories = categories
        self.version = version

    @classmethod
    def load(cls, path: Path | str) -> Menu:
        raw = Path(path).read_bytes()
        data = yaml.safe_load(raw) or {}
        cats = []
        for c in data.get("categories", []):
            items = tuple(
                MenuItem(code=i["code"], name=i["name"], category_id=c["id"], price=int(i["price"]),
                         description=i.get("description", ""),
                         aliases=tuple(i.get("aliases", [])),
                         available=i.get("available", True), veg=i.get("veg", False))
                for i in c.get("items", [])
            )
            cats.append(Category(id=c["id"], title=c["title"], items=items))
        return cls(data.get("currency", "NPR"), tuple(cats), hashlib.sha1(raw).hexdigest()[:8])

    def get_item(self, code: str) -> MenuItem | None:
        raise NotImplementedError

    def get_category(self, category_id: str) -> Category | None:
        raise NotImplementedError

    def available_categories(self) -> list[Category]:
        raise NotImplementedError

    def available_items(self, category_id: str) -> list[MenuItem]:
        raise NotImplementedError

    def search(self, text: str, limit: int = 5) -> list[tuple[MenuItem, float]]:
        raise NotImplementedError

    def prompt_block(self) -> str:
        raise NotImplementedError
