"""WhatsApp through the local linked-device bridge (bridge/whatsapp-web), not the Cloud API.

The bridge links an ordinary WhatsApp number like WhatsApp Web does. WhatsApp shows no buttons
or lists on such a number, so a choice of 2 to 12 options is sent as a single-choice poll the
customer taps (WHATSAPP_WEB_POLLS=true, the default); the bridge turns the tap into a
"poll_vote" message carrying the option's id. Other choices, and every choice when polls are
off, are a numbered text menu. Typed numbers always work: the engine accepts them for the
options it showed last. Messages are free: no 24 h window, no monthly quota. See
docs/WHATSAPP_WEB_BRIDGE.md for the risks.
"""
from __future__ import annotations

import hmac
import logging
import re
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

from app.channels.base import CallResult, ChannelAdapter, truncate
from app.contracts import Channel, IncomingMessage, Option, OutgoingMessage
from app.core.messages import t

log = logging.getLogger(__name__)

TEXT_LIMIT = 4096
CAPTION_LIMIT = 1024
MAX_INBOUND_TEXT = 4096
BACK_ID = "NAV:back"
DETAIL_INDENT = "    "   # lines a description up under its title
POLL_MIN_OPTIONS = 2
POLL_MAX_OPTIONS = 12
POLL_NAME_LIMIT = 255
POLL_QUESTION_LIMIT = 200   # a longer last paragraph stays in the text message
POLL_OPTION_LIMIT = 100
_PAYLOAD = re.compile(r"^[A-Za-z]+(:[\x21-\x7e]*)?$")
_FORMATTING = re.compile(r"(?<!\w)[*_~]+|[*_~]+(?!\w)")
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


def _plain(value: str) -> str:
    """Polls show text as typed: drop WhatsApp *bold* / _italic_ markers."""
    return _FORMATTING.sub("", value).strip()


def poll_option_names(options: list[Option]) -> list[str]:
    """Option texts in the same numbering as the text menu ('1. Momo', '0. Back').

    Quantity choices keep their bare titles (1, 2, 3, Remove): typed numbers are quantities
    there. Every name is different, as WhatsApp requires.
    """
    if all(o.id.startswith("QTY:") for o in options):
        names = [_plain(o.title) for o in options]
    else:
        names, n = [], 0
        for opt in options:
            if opt.id == BACK_ID:
                names.append(f"0. {_plain(opt.title)}")
                continue
            n += 1
            name = f"{n}. {_plain(opt.title)}"
            if opt.description:
                name += f" · {_plain(opt.description)}"
            names.append(name)
    out: list[str] = []
    for name in names:
        name = truncate(name, POLL_OPTION_LIMIT)
        while name in out:   # identical titles: keep them apart
            name = truncate(name, POLL_OPTION_LIMIT - 1) + "'"
        out.append(name)
    return out


def can_poll(msg: OutgoingMessage) -> bool:
    return POLL_MIN_OPTIONS <= len(msg.options) <= POLL_MAX_OPTIONS


def _is_question(paragraph: str) -> bool:
    plain = _plain(paragraph)
    return (len(plain) <= POLL_QUESTION_LIMIT and "://" not in plain
            and ("?" in plain or plain.endswith(":")))


def split_question(msg: OutgoingMessage) -> tuple[str, str]:
    """(text to send before the poll, poll question).

    The last paragraph of the text becomes the question when it is a short question ("...?"
    or "...:"); the rest (header,
    earlier paragraphs, pay link, footer) goes in a normal text message first. A lone header
    joins the question instead of costing a message of its own.
    """
    paragraphs = [p for p in (msg.text or "").split("\n\n") if p.strip()]
    question = ""
    if paragraphs and _is_question(paragraphs[-1]):
        question = paragraphs.pop()
    header = msg.header.strip() if msg.header and msg.header.strip() not in (msg.text or "") \
        else None
    before: list[str] = []
    if paragraphs:
        if header:
            before.append(f"*{header}*")
        before.extend(paragraphs)
    elif header and question:
        question = f"{header} · {_plain(question)}"
    elif header:
        before.append(f"*{header}*")
    if msg.url_button:
        before.append(f"{msg.url_button.title}: {msg.url_button.url}")
    if msg.footer:
        before.append(f"_{msg.footer}_")
    question = _plain(question) or t("poll_question")
    return "\n\n".join(before), truncate(question, POLL_NAME_LIMIT)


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
        path = {"image": "/send-image", "poll": "/send-poll"}.get(str(body.get("type")), "/send")
        return self.endpoint() + path

    @staticmethod
    def body_kind(body: dict[str, Any]) -> str:
        return "poll" if body.get("type") == "poll" else ChannelAdapter.body_kind(body)

    @property
    def polls(self) -> bool:
        return bool(self.settings.whatsapp_web_polls)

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
        if mtype == "poll_vote":
            # a tap on one of our polls: the option id when the bridge has it, else its number
            payload = str(m.get("payload") or "").strip()
            if len(payload) <= 64 and _PAYLOAD.match(payload):
                return IncomingMessage(kind="payload", payload=payload,
                                       text=str(m.get("option") or "")[:200], **base)
            if body.isdigit():
                return IncomingMessage(kind="text", text=body, **base)
            return None
        if mtype == "text" and body:
            return IncomingMessage(kind="text", text=body, **base)
        return IncomingMessage(kind="unsupported", **base)

    # ---------------------------------------------------------------- render
    def render(self, user_id: str, msg: OutgoingMessage) -> list[dict[str, Any]]:
        if self.polls and can_poll(msg):
            return self.render_with_poll(user_id, msg)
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

    def _image_body(self, user_id: str, msg: OutgoingMessage) -> dict[str, Any]:
        image: dict[str, Any] = {"type": "image", "to": user_id}
        if msg.image_path and msg.image_path.startswith(("http://", "https://", "/")):
            image["url"] = msg.image_path
        else:
            image["path"] = msg.image_path
        return image

    def render_with_poll(self, user_id: str, msg: OutgoingMessage) -> list[dict[str, Any]]:
        """[image], [text before the question], then the poll of the options."""
        before, question = split_question(msg)
        bodies: list[dict[str, Any]] = []
        if msg.image_path:
            image = self._image_body(user_id, msg)
            if before and len(before) <= CAPTION_LIMIT:
                image["caption"] = before
                before = ""
            bodies.append(image)
        if before:
            bodies.append({"type": "text", "to": user_id, "text": truncate(before, TEXT_LIMIT)})
        names = poll_option_names(msg.options)
        bodies.append({"type": "poll", "to": user_id, "name": question, "selectableCount": 1,
                       "options": [{"name": name, "id": opt.id}
                                   for name, opt in zip(names, msg.options, strict=True)]})
        return bodies

    async def send_detailed(self, user_id: str, msg: OutgoingMessage) -> list[CallResult]:
        """As the base class, but a poll the bridge does not know (an old bridge that was not
        restarted after an update answers 404) falls back to the numbered text menu."""
        try:
            bodies = self.render(user_id, msg)
        except Exception as exc:
            log.exception("%s render failed", self.channel)
            return [CallResult("text", False, None, f"render failed: {exc}"[:200])]
        results: list[CallResult] = []
        for body in bodies:
            res = await self.post(body)
            if not res.ok and body.get("type") == "poll" and res.status_code == 404:
                log.warning("whatsapp web: the bridge cannot send polls (update and restart it); "
                            "sending a numbered menu instead")
                fallback = render_text(OutgoingMessage(text=body["name"], options=msg.options))
                res = await self.post({"type": "text", "to": user_id,
                                       "text": truncate(fallback, TEXT_LIMIT)})
            results.append(res)
            if not res.ok:
                break
        return results
