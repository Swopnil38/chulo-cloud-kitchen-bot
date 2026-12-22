"""Public pages for customers: the home page ("/") and the privacy policy ("/privacy").

Both are reachable through the Cloudflare tunnel. They show only what a customer may see: the
menu, opening hours, delivery terms and the WhatsApp link. No order or customer data.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from app.container import Container
from app.contracts import PaymentMethod
from app.core import clock, text
from app.web.deps import get_container

ContainerDep = Annotated[Container, Depends(get_container)]

router = APIRouter()

PRIVACY_FILE = Path(__file__).resolve().parents[2] / "PRIVACY.md"
# Short: the open/closed line must not go stale for long, but a burst of visitors from a shared
# link should not each rebuild the page
PUBLIC_CACHE = "public, max-age=60"

PAYMENT_LABELS = {
    PaymentMethod.COD: "Cash on delivery",
    PaymentMethod.ESEWA: "eSewa",
    PaymentMethod.KHALTI: "Khalti",
    PaymentMethod.FONEPAY: "Fonepay QR",
}


@dataclass(frozen=True, slots=True)
class OpenState:
    is_open: bool
    hours: str        # "10:00 AM - 9:30 PM" or "24 hours"
    line: str         # "Taking orders until 9:30 PM" / "Opens tomorrow at 10:00 AM"


def open_state(c: Container, now: datetime | None = None) -> OpenState:
    s = c.settings
    now = now or clock.utcnow()
    opens, closes = clock.parse_open_hours(s.open_hours)
    hours = clock.opening_text(s)
    if opens == closes:
        return OpenState(True, hours, "Taking orders all day")
    if clock.is_open(now, s):
        return OpenState(True, hours, f"Taking orders until {clock.format_time(closes)}")
    local = clock.to_local(now, s.timezone).time()
    day = "today" if local < opens else "tomorrow"
    return OpenState(False, hours, f"Opens {day} at {clock.format_time(opens)}")


def faq_answer(faq_text: str, heading: str) -> str:
    """The answer under '## <heading>' in data/faq.md, without the keywords line."""
    lines: list[str] = []
    inside = False
    for line in faq_text.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip().lower() == heading.lower()
            continue
        if inside and line.strip() and not line.lower().startswith("keywords:"):
            lines.append(line.strip())
    return " ".join(lines).replace("*", "")


def _first_sentence(value: str) -> str:
    head, sep, _ = value.partition(". ")
    return head + "." if sep else value


def whatsapp_order_url(c: Container) -> str | None:
    digits = "".join(ch for ch in c.settings.whatsapp_chat_number if ch.isdigit())
    return f"https://wa.me/{digits}?text=hi" if len(digits) >= 8 else None


def _base_url(c: Container, request: Request) -> str:
    base = c.settings.public_base_url.rstrip("/")
    return base if base.startswith("https://") else str(request.base_url).rstrip("/")


@router.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def home(request: Request, c: ContainerDep) -> Response:
    s = c.settings
    menu = [(cat, c.menu.available_items(cat.id)) for cat in c.menu.available_categories()]
    has_veg = any(i.veg for _, items in menu for i in items)
    base = _base_url(c, request)
    return c.templates.TemplateResponse(request, "home.html", {
        "kitchen_name": s.kitchen_name,
        "tagline": s.kitchen_tagline.strip(),
        "state": open_state(c),
        "order_url": whatsapp_order_url(c),
        "kitchen_phone": s.kitchen_phone.strip() or None,
        "menu": menu,
        "has_veg": has_veg,
        "money": text.money,
        "delivery_fee": text.money(s.delivery_fee_npr),
        "free_above": text.money(s.free_delivery_above_npr) if s.free_delivery_above_npr else None,
        "min_order": text.money(s.min_order_npr) if s.min_order_npr else None,
        "area": _first_sentence(faq_answer(c.faq_text, "Delivery area")),
        "delivery_time": _first_sentence(faq_answer(c.faq_text, "Delivery time")),
        "payments": [PAYMENT_LABELS[m] for m in c.payments.available_methods()
                     if m in PAYMENT_LABELS],
        "page_url": base + "/",
        "og_image": base + "/static/og.png",
    }, headers={"Cache-Control": PUBLIC_CACHE})


# ---------------------------------------------------------------- privacy

_INLINE = [
    (re.compile(r"\*\*(.+?)\*\*"), r"<strong>\1</strong>"),
    (re.compile(r"(?<![\w*])[_*](.+?)[_*](?![\w*])"), r"<em>\1</em>"),
    (re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)"), r'<a href="\2" rel="noopener">\1</a>'),
]


def _inline(value: str) -> str:
    out = html.escape(value, quote=False)
    for pattern, repl in _INLINE:
        out = pattern.sub(repl, out)
    return out


def markdown_to_html(source: str) -> tuple[str, str]:
    """(title, body html) for the small Markdown subset PRIVACY.md uses: headings, paragraphs,
    bullet lists, bold, italics and links. Anything else is shown as plain escaped text."""
    title = ""
    out: list[str] = []
    para: list[str] = []
    items: list[str] = []

    def flush() -> None:
        if para:
            out.append(f"<p>{_inline(' '.join(para))}</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for raw in source.splitlines():
        line = raw.strip()
        if not line:
            flush()
        elif line.startswith("#"):
            flush()
            level = len(line) - len(line.lstrip("#"))
            content = line[level:].strip()
            if level == 1 and not title:
                title = content
            else:
                out.append(f"<h2>{_inline(content)}</h2>")
        elif line.startswith(("- ", "* ")):
            if para:
                flush()
            items.append(line[2:])
        elif items and raw.startswith("  "):
            items[-1] += " " + line            # wrapped list item
        else:
            if items:
                flush()
            para.append(line)
    flush()
    return title or "Privacy policy", "\n".join(out)


@router.api_route("/privacy", methods=["GET", "HEAD"], include_in_schema=False)
async def privacy(request: Request, c: ContainerDep) -> Response:
    if not PRIVACY_FILE.exists():
        raise HTTPException(status_code=404)
    title, body = markdown_to_html(PRIVACY_FILE.read_text(encoding="utf-8"))
    return c.templates.TemplateResponse(request, "privacy.html", {
        "kitchen_name": c.settings.kitchen_name,
        "title": title,
        "body": body,
        "order_url": whatsapp_order_url(c),
    }, headers={"Cache-Control": "public, max-age=3600"})

