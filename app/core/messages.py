"""Customer-facing wording, loaded from data/messages.yaml so the owner can edit it.

`SPEC` lists every key and the placeholders it may use. The file is checked strictly at
startup: a missing or unknown key, an unknown placeholder or an over-long button label is
an error with a clear message (like menu.yaml), never a broken reply at dinner time.
"""
from __future__ import annotations

import logging
import string
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "data" / "messages.yaml"
MAX_LABEL = 20          # WhatsApp button / list button title
MAX_MESSAGE = 1000      # engine rule for one message text

# key -> placeholders it may use
SPEC: dict[str, tuple[str, ...]] = {
    # welcome
    "hello": (), "hello_named": ("name",), "welcome": ("kitchen",),
    "hours_open": ("hours",), "hours_closed": ("hours",),
    "delivery_info": ("fee", "free_above"), "delivery_info_flat": ("fee",),
    "delivery_info_free": (), "greeting_prompt": (), "home_prompt": (),
    "opt_menu": (), "opt_cart": (), "opt_status": (), "opt_staff": (),
    # help and errors
    "help": (), "not_understood": (), "text_only": (), "media_received": (),
    "generic_error": (), "closed_now": ("hours",),
    # numbered menus
    "reply_hint": (), "reply_hint_back": (), "qty_hint": ("choices",),
    "qty_hint_remove": ("choices",), "or_word": (), "poll_question": (),
    # menu
    "menu_header": (), "menu_text": (), "menu_list_button": (),
    "category_row": ("count", "price"), "items_text": (), "items_list_button": (),
    "item_row": ("marker", "price", "description"), "item_row_short": ("marker", "price"),
    "veg_marker": (), "nonveg_marker": (), "opt_back": (), "back_to_categories": (),
    "back_to_cart": (), "opt_view_cart": (), "view_cart_row": ("count", "total"),
    "category_unavailable": (), "item_unavailable": (), "items_removed": ("items",),
    "choose_item_first": (),
    # quantity
    "qty_add": ("item", "price"), "qty_set": ("item", "qty"), "qty_invalid": ("low", "high"),
    "opt_remove": (),
    # cart
    "added": ("qty", "item"), "added_many": ("items",), "added_capped": ("qty", "item", "max"),
    "updated": ("qty", "item"), "removed": ("item",), "cart_full": ("max",),
    "cart_title": (), "line": ("qty", "item", "amount"), "line_short": ("qty", "item"),
    "line_capped": ("item", "qty", "max"),
    "subtotal": ("amount",),
    "delivery": ("amount",), "delivery_free": (), "total": ("amount",),
    "free_delivery_progress": ("amount",), "cart_empty": (), "cart_cleared": (),
    "opt_checkout": (), "opt_add_more": (), "opt_edit_cart": (),
    "opt_clear_cart": (), "cart_list_button": (), "edit_cart_header": (),
    "edit_cart_text": (), "edit_cart_more": ("shown", "count"), "edit_row": ("qty", "amount"),
    "not_in_cart": (), "below_minimum": ("minimum", "missing"),
    # delivery details
    "saved_details": ("name", "phone", "address"), "opt_same_address": (),
    "opt_new_address": (), "opt_change_details": (), "ask_name": (), "thanks_name": ("name",),
    "ask_phone": (), "ask_phone_wa": ("masked",), "opt_use_number": (), "ask_address": (),
    "invalid_name": (), "invalid_phone": (), "invalid_address": (),
    # payment choice and review
    "choose_payment": ("total",), "method_cod": (), "method_esewa": (), "method_khalti": (),
    "method_fonepay": (), "pay_method_unavailable": (), "pay_method_failed": (),
    "review_title": (), "payment_line": ("method",),
    "deliver_line": ("name", "phone", "address"), "note_line": ("note",),
    "review_prompt": (), "note_saved": ("note",), "opt_confirm": (),
    "opt_change_payment": (), "replaced_order": ("ref",),
    # receipts
    "order_ref": ("ref",), "order_confirmed": ("name",), "cod_due": ("amount",), "eta": (),
    "track_hint": (), "online_pay": ("amount", "method"), "pay_button": ("method",),
    "pay_footer": (), "fonepay_qr": ("amount", "ref"), "opt_paid": (), "opt_other_method": (),
    "payment_received": ("amount", "method", "name"), "payment_failed": ("ref", "reason"),
    "payment_claimed": ("ref",), "online_auto_confirm": (),
    "awaiting_payment": ("ref", "amount", "method"), "finish_payment_first": (),
    "already_placed": ("ref",),
    # order status
    "no_orders": (), "status_awaiting_payment": ("ref", "amount"),
    "status_confirmed": ("ref",), "status_preparing": ("ref",), "status_ready": ("ref",),
    "status_out_for_delivery": ("ref",), "status_out_for_delivery_cod": ("ref", "amount"),
    "status_delivered": ("ref",), "status_cancelled": ("ref",), "order_expired": ("ref",),
    # cancel
    "order_cancelled": ("ref",), "cart_cleared_cancel": (), "cancelled": (),
    "order_again": (),
    # staff
    "handoff": ("minutes",), "handoff_call": ("phone",), "handoff_closed": ("hours",),
    "handoff_cancel": ("ref", "contact"), "handoff_cancel_claimed": ("ref", "contact"),
    "contact_call": ("phone",), "contact_staff": (),
    # tap-to-order page
    "web_order_link": ("url", "valid"), "web_order_hours": ("hours",),
    "web_order_minutes": ("minutes",), "web_order_empty": (), "web_order_failed": (),
    "web_order_expired": (), "web_order_placed": ("ref",),
    # liquor (menu categories with section: liquor)
    "age_question": ("age",), "opt_age_yes": (), "opt_age_no": (), "age_declined": (),
    # web store orders, sent on WhatsApp to the phone typed at checkout
    "store_placed_cod": ("name", "ref", "total", "url"),
    "store_placed_online": ("name", "ref", "total", "method", "url"),
    "store_liquor_id": ("age",),
}

# labels shown on buttons / list buttons: WhatsApp cuts them at 20 characters
LABEL_KEYS = frozenset(k for k in SPEC if k.startswith("opt_")) | {
    "menu_list_button", "items_list_button", "cart_list_button", "method_cod",
    "method_esewa", "method_khalti", "method_fonepay"}


class MessagesError(ValueError):
    """messages.yaml is missing, unreadable or breaks a rule."""


def _fields(template: str) -> list[str]:
    names = []
    for _literal, name, spec, conv in string.Formatter().parse(template):
        if name is None:
            continue
        if spec or conv or not name.isidentifier():
            raise ValueError(f"use plain {{name}} placeholders, not {{{name}...}}")
        names.append(name)
    return names


def validate(raw: Any) -> tuple[dict[str, str], list[str]]:
    """Return (texts, problems); texts holds only the valid entries."""
    problems: list[str] = []
    texts: dict[str, str] = {}
    if not isinstance(raw, dict):
        return texts, ["the file must be a list of `key: text` lines"]
    for key in raw:
        if key not in SPEC:
            problems.append(f"{key}: unknown key (check the spelling)")
    for key, allowed in SPEC.items():
        if key not in raw:
            problems.append(f"{key}: missing")
            continue
        value = raw[key]
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{key}: must be a non-empty text")
            continue
        try:
            used = _fields(value)
        except ValueError as exc:
            problems.append(f"{key}: {exc}")
            continue
        unknown = sorted(set(used) - set(allowed))
        if unknown:
            ok = ", ".join("{" + a + "}" for a in allowed) or "none"
            problems.append(f"{key}: unknown placeholder {{{unknown[0]}}} (allowed: {ok})")
            continue
        if key in LABEL_KEYS and len(value) > MAX_LABEL:
            problems.append(f"{key}: {len(value)} characters, button labels allow {MAX_LABEL}")
            continue
        if len(value) > MAX_MESSAGE // 2:
            problems.append(f"{key}: too long ({len(value)} characters, max {MAX_MESSAGE // 2})")
            continue
        texts[key] = value.strip("\n")
    return texts, problems


@dataclass(frozen=True)
class Messages:
    texts: dict[str, str]
    source: str = ""

    @classmethod
    def load(cls, path: str | Path = DEFAULT_FILE) -> Messages:
        p = Path(path)
        try:
            raw = yaml.safe_load(p.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise MessagesError(f"{p}: file not found") from exc
        except yaml.YAMLError as exc:
            raise MessagesError(f"{p}: not valid YAML ({exc})") from exc
        texts, problems = validate(raw)
        if problems:
            raise MessagesError(f"{p}: " + "; ".join(problems))
        return cls(texts=texts, source=str(p))

    def get(self, key: str, **fields: Any) -> str:
        template = self.texts[key]
        if not fields:
            return template
        return template.format_map(fields)


_current: Messages | None = None


def install(messages: Messages) -> None:
    """Make `messages` the wording every reply uses (container build and reload)."""
    global _current
    _current = messages


def current() -> Messages:
    global _current
    if _current is None:
        _current = Messages.load(DEFAULT_FILE)
    return _current


def t(key: str, **fields: Any) -> str:
    """The text for `key` with its placeholders filled in."""
    return current().get(key, **fields)
