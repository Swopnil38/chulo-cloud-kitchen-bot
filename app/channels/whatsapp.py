"""WhatsApp Cloud API adapter: text, reply buttons, list, cta_url and image messages."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from app.channels.base import GRAPH_FB, ChannelAdapter, compose_text, truncate
from app.contracts import Channel, IncomingMessage, Option, OutgoingMessage

log = logging.getLogger(__name__)

TEXT_LIMIT = 4096
BODY_LIMIT = 1024          # reply-button / cta_url body and image caption
LIST_BODY_LIMIT = 4096     # interactive list body
HEADER_LIMIT = 60
FOOTER_LIMIT = 60
BUTTON_TITLE = 20
MAX_BUTTONS = 3
MAX_ROWS = 10
ROW_TITLE = 24
ROW_DESCRIPTION = 72
LIST_BUTTON = 20
SECTION_TITLE = 24
CTA_TEXT = 20
NO_TEXT_PROMPT = "Please choose:"
# message types that need no answer (and would cost a billable reply)
_IGNORED_TYPES = {"reaction", "system", "ephemeral", "request_welcome"}


def _timestamp(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _unique_titles(options: list[Option], limit: int) -> list[str]:
    """WhatsApp rejects duplicate button titles; make them unique after truncation."""
    seen: set[str] = set()
    titles: list[str] = []
    for opt in options:
        title = truncate(opt.title, limit) or opt.id[:limit]
        n = 2
        base = title
        while title in seen:
            suffix = f" {n}"
            title = truncate(base, limit - len(suffix)) + suffix
            n += 1
        seen.add(title)
        titles.append(title)
    return titles


class WhatsAppAdapter(ChannelAdapter):
    channel = Channel.WHATSAPP

    @property
    def enabled(self) -> bool:
        return bool(self.settings.whatsapp_enabled)

    def app_secret(self) -> str:
        return self.settings.meta_app_secret

    def endpoint(self) -> str:
        return (f"{GRAPH_FB}/{self.graph_version}/"
                f"{self.settings.whatsapp_phone_number_id}/messages")

    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.whatsapp_access_token}"}

    # ---------------------------------------------------------------- parse
    def parse(self, payload: dict[str, Any]) -> list[IncomingMessage]:
        if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
            return []
        out: list[IncomingMessage] = []
        for entry in payload.get("entry") or []:
            if not isinstance(entry, dict):
                continue
            for change in entry.get("changes") or []:
                if not isinstance(change, dict):
                    continue
                value = change.get("value")
                if not isinstance(value, dict):
                    continue
                names: dict[str, str] = {}
                for contact in value.get("contacts") or []:
                    if isinstance(contact, dict) and contact.get("wa_id"):
                        name = (contact.get("profile") or {}).get("name")
                        if name:
                            names[str(contact["wa_id"])] = str(name)
                first_name = next(iter(names.values()), None)
                for m in value.get("messages") or []:
                    if not isinstance(m, dict):
                        continue
                    try:
                        msg = self._parse_message(m, names.get(str(m.get("from")), first_name))
                    except Exception:
                        log.exception("whatsapp: could not parse message")
                        msg = None
                    if msg is not None:
                        out.append(msg)
                # value["statuses"] (sent/delivered/read/failed) are ignored on purpose
        return out

    def _parse_message(self, m: dict[str, Any], profile_name: str | None) -> IncomingMessage | None:
        sender = str(m.get("from") or "")
        wamid = str(m.get("id") or "")
        if not sender or not wamid:
            return None
        mtype = str(m.get("type") or "")
        if mtype in _IGNORED_TYPES:
            return None
        base = {"channel": Channel.WHATSAPP, "user_id": sender, "message_id": wamid,
                "profile_name": profile_name, "timestamp": _timestamp(m.get("timestamp")),
                "raw": m}
        if mtype == "text":
            body = str((m.get("text") or {}).get("body") or "").strip()
            if body:
                return IncomingMessage(kind="text", text=body, **base)
            return IncomingMessage(kind="unsupported", **base)
        if mtype == "interactive":
            inter = m.get("interactive") or {}
            reply = inter.get("button_reply") or inter.get("list_reply")
            if isinstance(reply, dict) and reply.get("id"):
                return IncomingMessage(kind="payload", payload=str(reply["id"]),
                                       text=str(reply.get("title", "")), **base)
            return IncomingMessage(kind="unsupported", **base)
        if mtype == "button":
            btn = m.get("button") or {}
            if btn.get("payload"):
                return IncomingMessage(kind="payload", payload=str(btn["payload"]),
                                       text=str(btn.get("text", "")), **base)
            return IncomingMessage(kind="text", text=str(btn.get("text", "")), **base)
        if mtype == "image":
            return IncomingMessage(kind="media", media_id=str((m.get("image") or {}).get("id", "")),
                                   text=str((m.get("image") or {}).get("caption", "") or ""),
                                   **base)
        return IncomingMessage(kind="unsupported", **base)

    # ---------------------------------------------------------------- render
    def _base(self, user_id: str) -> dict[str, Any]:
        return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": user_id}

    def _interactive(self, user_id: str, inner: dict[str, Any],
                     msg: OutgoingMessage) -> dict[str, Any]:
        if msg.header:
            inner["header"] = {"type": "text", "text": truncate(msg.header, HEADER_LIMIT)}
        if msg.footer:
            inner["footer"] = {"text": truncate(msg.footer, FOOTER_LIMIT)}
        return {**self._base(user_id), "type": "interactive", "interactive": inner}

    def _use_buttons(self, msg: OutgoingMessage) -> bool:
        n = len(msg.options)
        if n > MAX_BUTTONS:
            return False
        if msg.style == "buttons":
            return True
        if msg.style == "list":
            return False
        return not any(o.description for o in msg.options)

    def _options_body(self, user_id: str, body_text: str, msg: OutgoingMessage) -> dict[str, Any]:
        limit = BODY_LIMIT if self._use_buttons(msg) else LIST_BODY_LIMIT
        body = {"text": truncate(body_text or NO_TEXT_PROMPT, limit)}
        if self._use_buttons(msg):
            titles = _unique_titles(msg.options, BUTTON_TITLE)
            buttons = [{"type": "reply", "reply": {"id": o.id, "title": t}}
                       for o, t in zip(msg.options, titles, strict=True)]
            inner = {"type": "button", "body": body, "action": {"buttons": buttons}}
        else:
            options = msg.options[:MAX_ROWS]
            titles = _unique_titles(options, ROW_TITLE)
            rows: list[dict[str, Any]] = []
            for o, t in zip(options, titles, strict=True):
                row: dict[str, Any] = {"id": o.id, "title": t}
                if o.description:
                    row["description"] = truncate(o.description, ROW_DESCRIPTION)
                rows.append(row)
            section = {"title": truncate(msg.header or "Options", SECTION_TITLE), "rows": rows}
            inner = {"type": "list", "body": body,
                     "action": {"button": truncate(msg.list_button or "Choose", LIST_BUTTON),
                                "sections": [section]}}
        return self._interactive(user_id, inner, msg)

    def render(self, user_id: str, msg: OutgoingMessage) -> list[dict[str, Any]]:
        bodies: list[dict[str, Any]] = []
        text = msg.text or ""
        if msg.url_button and msg.options:
            # One billable call instead of two: the link goes in the body (clickable),
            # the options stay as buttons/list.
            # cut the text, never the link, so the payment URL always survives
            tail = f"{msg.url_button.title}: {msg.url_button.url}"
            text = f"{truncate(text, BODY_LIMIT - len(tail) - 2)}\n\n{tail}".strip()

        if msg.image_path:
            caption = text if not msg.options else ""
            image: dict[str, Any] = {"link": self.public_url(msg.image_path)}
            if caption:
                image["caption"] = truncate(caption, BODY_LIMIT)
            bodies.append({**self._base(user_id), "type": "image", "image": image})
            if msg.options:
                bodies.append(self._options_body(user_id, text, msg))
            return bodies

        if msg.options:
            return [self._options_body(user_id, text, msg)]

        if msg.url_button:
            inner = {"type": "cta_url", "body": {"text": truncate(text or msg.url_button.title,
                                                                  BODY_LIMIT)},
                     "action": {"name": "cta_url", "parameters": {
                         "display_text": truncate(msg.url_button.title, CTA_TEXT),
                         "url": msg.url_button.url}}}
            return [self._interactive(user_id, inner, msg)]

        plain = compose_text(OutgoingMessage(text=text, header=msg.header, footer=msg.footer),
                             with_numbered=False)
        if not plain:
            return []
        return [{**self._base(user_id), "type": "text",
                 "text": {"body": truncate(plain, TEXT_LIMIT), "preview_url": False}}]

    # ---------------------------------------------------------------- read receipts
    async def mark_read(self, msg: IncomingMessage) -> None:
        """Blue ticks; free and not counted in the budget. Never raises."""
        if not self.settings.whatsapp_mark_read or msg.channel is not Channel.WHATSAPP:
            return
        if not msg.message_id.startswith("wamid."):
            return
        body = {"messaging_product": "whatsapp", "status": "read", "message_id": msg.message_id}
        try:
            resp = await self.http.post(self.endpoint(), json=body, headers=self.auth_headers())
            if resp.status_code >= 300:
                log.info("whatsapp mark_read failed: HTTP %s", resp.status_code)
        except Exception as exc:
            log.info("whatsapp mark_read failed: %s", exc)
