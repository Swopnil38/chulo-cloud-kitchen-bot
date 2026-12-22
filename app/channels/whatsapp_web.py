"""WhatsApp through the local linked-device bridge (bridge/whatsapp-web), not the Cloud API.

The bridge links an ordinary WhatsApp number like WhatsApp Web does. It has no buttons or
lists, so every choice is rendered as a numbered text menu; the conversation engine already
accepts typed numbers for the options it showed last. Messages are free: no 24 h window,
no monthly quota. See docs/WHATSAPP_WEB_BRIDGE.md for the risks.
"""
from __future__ import annotations

import hmac
import logging
import re
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

from app.channels.base import ChannelAdapter, truncate
from app.contracts import Channel, IncomingMessage, Option, OutgoingMessage
from app.core.messages import t

log = logging.getLogger(__name__)

TEXT_LIMIT = 4096
CAPTION_LIMIT = 1024
MAX_INBOUND_TEXT = 4096
BACK_ID = "NAV:back"
DETAIL_INDENT = "    "   # lines a description up under its title
_PHONE = re.compile(r"^\d{6,15}$")
_USER_JID = re.compile(r"^\d{1,32}@(s\.whatsapp\.net|lid)$")


def _timestamp(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def bridge_user_id(payload: dict[str, Any]) -> str | None:
    """Phone digits when known (same id as the Cloud API uses), else the chat's JID."""
    phone = str(payload.get("phone") or "").strip()
    if _PHONE.match(phone):
        return phone
    jid = str(payload.get("from") or "").strip()
    if _USER_JID.match(jid):
        return jid
    return None


def token_ok(expected: str, received: str | None) -> bool:
    """Constant-time token check; an unset token never matches."""
    if not expected or not received:
        return False
    return hmac.compare_digest(expected.encode(), received.encode())


def _qty_hint(options: list[Option]) -> str:
    """Quantity choices: typed numbers are quantities there, so never number the options."""
    numbers = [o.title for o in options if o.id != "QTY:0"]
    choices = ", ".join(numbers[:-1])
    if len(numbers) > 1:
        choices += f" {t('or_word')} "
    choices += numbers[-1] if numbers else ""
    key = "qty_hint_remove" if any(o.id == "QTY:0" for o in options) else "qty_hint"
    return t(key, choices=choices)


def numbered_menu(options: list[Option]) -> str:
    """'1. Title' rows (description on an indented second line), '0. Back', then the hint.

    The back option is numbered 0, so the others keep the numbers 1..9 the engine expects
    (it always puts back last, and maps a typed 0 to back).
    """
    if options and all(o.id.startswith("QTY:") for o in options):
        return _qty_hint(options)
    rows = []
    back: Option | None = None
    n = 0
    for opt in options:
        if opt.id == BACK_ID:
            back = opt
            continue
        n += 1
        rows.append(f"{n}. {opt.title}")
        if opt.description:
            rows.append(f"{DETAIL_INDENT}{opt.description}")
    if back is not None:
        rows.append(f"0. {back.title}")
    menu = "\n".join(rows)
    return f"{menu}\n\n{t('reply_hint_back' if back else 'reply_hint')}"


def render_text(msg: OutgoingMessage) -> str:
    """Header, text, numbered options, plain pay link and footer as one WhatsApp text."""
    parts: list[str] = []
    if msg.header and msg.header.strip() not in (msg.text or ""):
        parts.append(f"*{msg.header.strip()}*")
    if msg.text:
        parts.append(msg.text)
    if msg.url_button:
        parts.append(f"{msg.url_button.title}: {msg.url_button.url}")
    if msg.options:
        parts.append(numbered_menu(msg.options))
    if msg.footer:
        parts.append(f"_{msg.footer}_")
    return "\n\n".join(p for p in parts if p)


class InboundRateLimiter:
    """Gentle per-customer limit: at most `limit` handled messages per rolling minute."""

    def __init__(self, limit: int, window: float = 60.0) -> None:
        self.limit = limit
        self.window = window
        self._seen: dict[str, deque[float]] = {}

    def allow(self, user_id: str, now: float | None = None) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic() if now is None else now
        q = self._seen.setdefault(user_id, deque())
        while q and now - q[0] >= self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self._seen) > 5000:   # forget idle customers
            for key in [k for k, v in self._seen.items() if not v]:
                del self._seen[key]
        return True


class WhatsAppWebAdapter(ChannelAdapter):
    """Channel.WHATSAPP served by the bridge when WHATSAPP_PROVIDER=web_bridge."""

    channel = Channel.WHATSAPP
    meta_webhook = False

    @property
    def enabled(self) -> bool:
        return bool(self.settings.whatsapp_enabled and self.settings.whatsapp_web_bridge)

    def app_secret(self) -> str:
        return ""

    def endpoint(self) -> str:
        return self.settings.bridge_url.rstrip("/")

    def endpoint_for(self, body: dict[str, Any]) -> str:
        path = "/send-image" if body.get("type") == "image" else "/send"
        return self.endpoint() + path

    def auth_headers(self) -> dict[str, str]:
        return {"X-Bridge-Token": self.settings.bridge_token}

    # ---------------------------------------------------------------- parse
    def parse(self, payload: dict[str, Any]) -> list[IncomingMessage]:
        """One bridge JSON object (or a list of them) -> IncomingMessages."""
        items = payload if isinstance(payload, list) else [payload]
        out: list[IncomingMessage] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                msg = self._parse_one(item)
            except Exception:
                log.exception("whatsapp web: could not parse message")
                msg = None
            if msg is not None:
                out.append(msg)
        return out

    def _parse_one(self, m: dict[str, Any]) -> IncomingMessage | None:
        user_id = bridge_user_id(m)
        message_id = str(m.get("message_id") or "").strip()
        if not user_id or not message_id:
            return None
        name = str(m.get("name") or "").strip()[:80] or None
        base = {"channel": Channel.WHATSAPP, "user_id": user_id,
                "message_id": f"waweb.{message_id}"[:128], "profile_name": name,
                "timestamp": _timestamp(m.get("timestamp")), "raw": m}
        mtype = str(m.get("type") or "text")
        body = str(m.get("text") or "").strip()[:MAX_INBOUND_TEXT]
        if mtype == "text" and body:
            return IncomingMessage(kind="text", text=body, **base)
        return IncomingMessage(kind="unsupported", **base)

    # ---------------------------------------------------------------- render
    def render(self, user_id: str, msg: OutgoingMessage) -> list[dict[str, Any]]:
        text = render_text(msg)
        if msg.image_path:
            image: dict[str, Any] = {"type": "image", "to": user_id}
            if msg.image_path.startswith(("http://", "https://", "/")):
                image["url"] = msg.image_path      # "/..." is fetched from the app by the bridge
            else:
                image["path"] = msg.image_path
            if text and not msg.options and len(text) <= CAPTION_LIMIT:
                image["caption"] = text
                return [image]
            bodies = [image]
            if text:
                bodies.append({"type": "text", "to": user_id,
                               "text": truncate(text, TEXT_LIMIT)})
            return bodies
        if not text:
            return []
        return [{"type": "text", "to": user_id, "text": truncate(text, TEXT_LIMIT)}]
