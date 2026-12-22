"""Menu model loaded from data/menu.yaml, with validation and fuzzy item search."""
from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

MAX_CATEGORIES = 9
MAX_ITEMS_PER_CATEGORY = 9      # available items; a WhatsApp list then fits items + "Back"
CODE_RE = re.compile(r"^[A-Z0-9-]{2,40}$")
CATEGORY_RE = re.compile(r"^[a-z0-9_]{2,20}$")
# product photo: a file under app/static/menu/, e.g. "momo/chicken-steam.webp"
IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)*\.(png|jpe?g|webp)$")
SECTIONS = ("food", "liquor")
MAX_TAGS = 5
_WORD_RE = re.compile(r"[^\w\s]+", re.UNICODE)


class MenuError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class MenuItem:
    code: str               # ^[A-Z0-9-]{2,40}$ unique
    name: str               # <= 24 chars (WhatsApp row title)
    category_id: str
    price: int              # NPR > 0
    description: str = ""   # <= 72 chars
    aliases: tuple[str, ...] = ()
    available: bool = True
    veg: bool = False
    section: str = "food"   # "food" | "liquor" (liquor follows the LIQUOR_* rules)
    image: str = ""         # path under app/static/menu/, "" = drawn placeholder
    size: str = ""          # "650 ml", "Full plate"; <= 16 chars
    abv: float | None = None  # alcohol by volume in %, liquor only
    tags: tuple[str, ...] = ()
    popular: bool = False

    @property
    def is_liquor(self) -> bool:
        return self.section == "liquor"


@dataclass(frozen=True, slots=True)
class Category:
    id: str                 # ^[a-z0-9_]{2,20}$
    title: str              # <= 20 chars
    items: tuple[MenuItem, ...]
    section: str = "food"   # default section of its items

    @property
    def is_liquor(self) -> bool:
        return self.section == "liquor"


def normalize(text: str) -> str:
    """Lower-case, punctuation removed, whitespace collapsed."""
    return " ".join(_WORD_RE.sub(" ", text.lower()).split())


def _bool(value: Any, field: str, where: str) -> bool:
    if isinstance(value, bool):
        return value
    raise MenuError(f"{where}: '{field}' must be true or false")


def _section(value: Any, where: str) -> str:
    section = str(value).strip().lower()
    if section not in SECTIONS:
        raise MenuError(f"{where}: section must be one of {', '.join(SECTIONS)}")
    return section


def _parse_item(raw: Any, category_id: str, where: str, section: str = "food") -> MenuItem:
    if not isinstance(raw, dict):
        raise MenuError(f"{where}: each item must be a mapping")
    code = str(raw.get("code", "")).strip()
    if not CODE_RE.match(code):
        raise MenuError(f"{where}: code {code!r} must match {CODE_RE.pattern}")
    where = f"{where} {code}"
    name = str(raw.get("name", "")).strip()
    if not name or len(name) > 24:
        raise MenuError(f"{where}: name is required and must be <= 24 chars")
    price = raw.get("price")
    if isinstance(price, bool) or not isinstance(price, int) or price <= 0:
        raise MenuError(f"{where}: price must be a positive whole number of rupees")
    description = str(raw.get("description", "") or "").strip()
    if len(description) > 72:
        raise MenuError(f"{where}: description must be <= 72 chars")
    aliases_raw = raw.get("aliases", []) or []
    if not isinstance(aliases_raw, list):
        raise MenuError(f"{where}: aliases must be a list")
    aliases = tuple(normalize(str(a)) for a in aliases_raw if normalize(str(a)))
    if raw.get("section") is not None and _section(raw["section"], where) != section:
        raise MenuError(f"{where}: section {raw['section']!r} differs from its category "
                        f"({section}); put liquor items in a category with section: liquor")
    image = str(raw.get("image", "") or "").strip()
    if image and (not IMAGE_RE.match(image) or ".." in image):
        raise MenuError(f"{where}: image must be a .png/.jpg/.webp path under app/static/menu/ "
                        "in lower case, e.g. momo/chicken-steam.webp")
    size = str(raw.get("size", "") or "").strip()
    if len(size) > 16:
        raise MenuError(f"{where}: size must be <= 16 chars")
    abv_raw = raw.get("abv")
    abv: float | None = None
    if abv_raw is not None:
        if isinstance(abv_raw, bool) or not isinstance(abv_raw, int | float) \
                or not 0 <= abv_raw <= 100:
            raise MenuError(f"{where}: abv must be a number from 0 to 100 (percent)")
        abv = float(abv_raw)
    tags_raw = raw.get("tags", []) or []
    if not isinstance(tags_raw, list) or len(tags_raw) > MAX_TAGS:
        raise MenuError(f"{where}: tags must be a list of at most {MAX_TAGS} words")
    tags = tuple(str(t).strip()[:20] for t in tags_raw if str(t).strip())
    return MenuItem(
        code=code, name=name, category_id=category_id, price=price, description=description,
        aliases=aliases,
        available=_bool(raw.get("available", True), "available", where),
        veg=_bool(raw.get("veg", False), "veg", where),
        section=section, image=image, size=size, abv=abv, tags=tags,
        popular=_bool(raw.get("popular", False), "popular", where),
    )


class Menu:
    def __init__(self, currency: str, categories: tuple[Category, ...], version: str) -> None:
        self.currency = currency
        self.categories = categories
        self.version = version
        self._items: dict[str, MenuItem] = {
            item.code: item for cat in categories for item in cat.items
        }
        self._cats: dict[str, Category] = {cat.id: cat for cat in categories}

    # ------------------------------------------------------------------ loading

    @classmethod
    def load(cls, path: Path | str) -> Menu:
        p = Path(path)
        try:
            raw = p.read_bytes()
        except OSError as exc:
            raise MenuError(f"cannot read menu file {p}: {exc}") from exc
        try:
            data = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            raise MenuError(f"menu file {p} is not valid YAML: {exc}") from exc
        return cls.from_dict(data, version=hashlib.sha1(raw).hexdigest()[:8])

    @classmethod
    def from_dict(cls, data: Any, version: str = "inline") -> Menu:
        if not isinstance(data, dict):
            raise MenuError("menu must be a mapping with 'currency' and 'categories'")
        currency = str(data.get("currency", "NPR"))
        cats_raw = data.get("categories")
        if not isinstance(cats_raw, list) or not cats_raw:
            raise MenuError("menu needs a non-empty 'categories' list")
        if len(cats_raw) > MAX_CATEGORIES:
            raise MenuError(f"at most {MAX_CATEGORIES} categories are allowed")
        seen_codes: set[str] = set()
        seen_cats: set[str] = set()
        categories: list[Category] = []
        for c in cats_raw:
            if not isinstance(c, dict):
                raise MenuError("each category must be a mapping")
            cid = str(c.get("id", "")).strip()
            if not CATEGORY_RE.match(cid):
                raise MenuError(f"category id {cid!r} must match {CATEGORY_RE.pattern}")
            if cid in seen_cats:
                raise MenuError(f"duplicate category id {cid!r}")
            seen_cats.add(cid)
            title = str(c.get("title", "")).strip()
            if not title or len(title) > 20:
                raise MenuError(f"category {cid}: title is required and must be <= 20 chars")
            items_raw = c.get("items") or []
            if not isinstance(items_raw, list):
                raise MenuError(f"category {cid}: items must be a list")
            section = _section(c.get("section", "food"), f"category {cid}")
            items = tuple(_parse_item(i, cid, f"category {cid}", section) for i in items_raw)
            for item in items:
                if item.code in seen_codes:
                    raise MenuError(f"duplicate item code {item.code!r}")
                seen_codes.add(item.code)
            if sum(1 for i in items if i.available) > MAX_ITEMS_PER_CATEGORY:
                raise MenuError(
                    f"category {cid}: at most {MAX_ITEMS_PER_CATEGORY} available items "
                    "(split it into two categories)"
                )
            categories.append(Category(id=cid, title=title, items=items, section=section))
        return cls(currency, tuple(categories), version)

    # ------------------------------------------------------------------ queries

    def get_item(self, code: str) -> MenuItem | None:
        return self._items.get(code)

    def get_category(self, category_id: str) -> Category | None:
        return self._cats.get(category_id)

    def all_items(self) -> list[MenuItem]:
        return list(self._items.values())

    def available_categories(self) -> list[Category]:
        return [c for c in self.categories if any(i.available for i in c.items)]

    def available_items(self, category_id: str) -> list[MenuItem]:
        cat = self._cats.get(category_id)
        return [i for i in cat.items if i.available] if cat else []

    def has_liquor(self) -> bool:
        return any(i.is_liquor and i.available for i in self._items.values())

    def find(self, text: str) -> list[MenuItem]:
        """Store search: available items whose name, size, tags, description, category or
        aliases contain every word of `text` (case and punctuation ignored)."""
        words = normalize(text).split()
        if not words:
            return []
        out: list[MenuItem] = []
        for item in self._items.values():
            if not item.available:
                continue
            cat = self._cats.get(item.category_id)
            hay = normalize(" ".join((item.name, item.size, item.description, " ".join(item.tags),
                                      cat.title if cat else "", " ".join(item.aliases),
                                      item.section)))
            if all(w in hay for w in words):
                out.append(item)
        return out

    def search(self, text: str, limit: int = 5) -> list[tuple[MenuItem, float]]:
        """Best available items for free text, by alias/name match then difflib ratio."""
        query = normalize(text)
        if not query:
            return []
        padded = f" {query} "
        scored: list[tuple[MenuItem, float]] = []
        for item in self._items.values():
            if not item.available:
                continue
            best = 0.0
            for cand in (normalize(item.name), normalize(item.code), *item.aliases):
                if not cand:
                    continue
                if cand == query:
                    score = 1.0
                elif f" {cand} " in padded:
                    # whole phrase inside the text: longer phrases are more specific
                    score = 0.8 + 0.15 * min(len(cand) / max(len(query), 1), 1.0)
                else:
                    score = difflib.SequenceMatcher(None, query, cand).ratio() * 0.9
                best = max(best, score)
            if best >= 0.6:
                scored.append((item, round(best, 4)))
        scored.sort(key=lambda pair: (-pair[1], pair[0].code))
        return scored[:limit]

    def prompt_block(self) -> str:
        """'CODE | Name | Rs price | aliases' one per line, available items only."""
        lines = []
        for item in self._items.values():
            if item.available:
                lines.append(f"{item.code} | {item.name} | Rs {item.price} | "
                             f"{', '.join(item.aliases)}")
        return "\n".join(lines)
