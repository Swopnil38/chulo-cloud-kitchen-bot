"""Facebook Messenger adapter (Send API) plus the shared Page-style messaging logic."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from app.channels.base import GRAPH_FB, ChannelAdapter, compose_text, strip_bold, truncate
from app.contracts import Channel, IncomingMessage, OutgoingMessage

log = logging.getLogger(__name__)

MAX_QUICK_REPLIES = 13
QUICK_REPLY_TITLE = 20
NO_TEXT_PROMPT = "Please choose:"
# attachment types that carry no order information; dropped silently
_IGNORED_ATTACHMENTS = {"story_mention", "fallback", "ig_reel", "reel", "share", "ig_post"}


def _timestamp(value: Any) -> datetime | None:
    try:
        ms = int(value)
    except (TypeError, ValueError):
        return None
    try:
        return datetime.fromtimestamp(ms / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


class PageMessagingAdapter(ChannelAdapter):
    """Common parse/render for Messenger and Instagram (same `messaging[]` shape)."""

    webhook_object: str = "page"
    text_limit: int = 2000

    # ---------------------------------------------------------------- parse
    def parse(self, payload: dict[str, Any]) -> list[IncomingMessage]:
        if not isinstance(payload, dict) or payload.get("object") != self.webhook_object:
            return []
        out: list[IncomingMessage] = []
        for entry in payload.get("entry") or []:
            if not isinstance(entry, dict):
                continue
            own_id = str(entry.get("id", ""))
            events = list(entry.get("messaging") or [])
            for change in entry.get("changes") or []:
                if isinstance(change, dict) and change.get("field") == "messages" \
                        and isinstance(change.get("value"), dict):
                    events.append(change["value"])
            for event in events:
                if not isinstance(event, dict):
                    continue
                try:
                    msg = self._parse_event(event, own_id)
                except Exception:
                    log.exception("%s: could not parse event", self.channel)
                    msg = None
                if msg is not None:
                    out.append(msg)
        return out

    def _parse_event(self, ev: dict[str, Any], own_id: str) -> IncomingMessage | None:
        sender = str((ev.get("sender") or {}).get("id", "") or "")
        if not sender or (own_id and sender == own_id):
            return None
        ts = _timestamp(ev.get("timestamp"))
        fallback_id = f"{sender}:{ev.get('timestamp', '')}"

        if isinstance(ev.get("message"), dict):
            m = ev["message"]
            if m.get("is_echo") or m.get("is_deleted"):
                return None
            mid = str(m.get("mid") or fallback_id)
            base = {"channel": self.channel, "user_id": sender, "message_id": mid,
                    "timestamp": ts, "raw": ev}
            qr = m.get("quick_reply")
            if isinstance(qr, dict) and qr.get("payload"):
                return IncomingMessage(kind="payload", payload=str(qr["payload"]),
                                       text=str(m.get("text", "")), **base)
            text = str(m.get("text") or "").strip()
            if text:
                return IncomingMessage(kind="text", text=text, **base)
            for att in m.get("attachments") or []:
                if not isinstance(att, dict):
                    continue
                atype = att.get("type")
                apayload = att.get("payload") or {}
                if atype == "image" and not apayload.get("sticker_id"):
                    return IncomingMessage(kind="media", media_id=str(apayload.get("url", "")),
                                           **base)
                if atype in _IGNORED_ATTACHMENTS:
                    return None
            if m.get("attachments") or m.get("is_unsupported"):
                return IncomingMessage(kind="unsupported", **base)
            return None

        if isinstance(ev.get("postback"), dict):
            pb = ev["postback"]
            if not pb.get("payload"):
                return None
            mid = str(pb.get("mid") or fallback_id)
            return IncomingMessage(channel=self.channel, user_id=sender, message_id=mid,
                                   kind="payload", payload=str(pb["payload"]),
                                   text=str(pb.get("title", "")), timestamp=ts, raw=ev)
        # delivery, read, reaction, referral, optin, ...: nothing to answer
        return None

    # ---------------------------------------------------------------- render
    def _wrap(self, user_id: str, message: dict[str, Any]) -> dict[str, Any]:
        return {"recipient": {"id": user_id}, "messaging_type": "RESPONSE", "message": message}

    def _limit(self, text: str) -> str:
        return truncate(text, self.text_limit)

    def _quick_replies(self, msg: OutgoingMessage) -> list[dict[str, str]]:
        return [{"content_type": "text", "title": truncate(strip_bold(o.title), QUICK_REPLY_TITLE),
                 "payload": o.id} for o in msg.options[:MAX_QUICK_REPLIES]]

    image_key = "attachment"

    def _image_body(self, user_id: str, path: str) -> dict[str, Any]:
        return self._wrap(user_id, {self.image_key: {
            "type": "image", "payload": {"url": self.public_url(path)}}})

    def _url_bodies(self, user_id: str, text: str, msg: OutgoingMessage) -> list[dict[str, Any]]:
        raise NotImplementedError

    def render(self, user_id: str, msg: OutgoingMessage) -> list[dict[str, Any]]:
        bodies: list[dict[str, Any]] = []
        image_body: dict[str, Any] | None = None
        if msg.image_path:
            image_body = self._image_body(user_id, msg.image_path)
            bodies.append(image_body)
        with_numbered = any(o.description for o in msg.options)
        # Messenger and Instagram do not render WhatsApp-style *bold*
        text = strip_bold(compose_text(msg, with_numbered=with_numbered))
        if msg.url_button:
            bodies.extend(self._url_bodies(user_id, text, msg))
        elif text or msg.options:
            bodies.append(self._wrap(user_id, {"text": self._limit(text or NO_TEXT_PROMPT)}))
        if msg.options and bodies:
            if bodies[-1] is image_body:
                bodies.append(self._wrap(user_id, {"text": NO_TEXT_PROMPT}))
            last = bodies[-1]["message"]
            last["quick_replies"] = self._quick_replies(msg)
        return bodies


class MessengerAdapter(PageMessagingAdapter):
    channel = Channel.MESSENGER
    webhook_object = "page"
    text_limit = 2000
    template_text_limit = 640

    @property
    def enabled(self) -> bool:
        return bool(self.settings.messenger_enabled)

    def app_secret(self) -> str:
        return self.settings.meta_app_secret

    def endpoint(self) -> str:
        return f"{GRAPH_FB}/{self.graph_version}/me/messages"

    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.messenger_page_access_token}"}

    def _url_bodies(self, user_id: str, text: str, msg: OutgoingMessage) -> list[dict[str, Any]]:
        assert msg.url_button is not None
        button = {"type": "web_url", "url": msg.url_button.url,
                  "title": truncate(msg.url_button.title, 20)}
        bodies: list[dict[str, Any]] = []
        if len(text) > self.template_text_limit:
            bodies.append(self._wrap(user_id, {"text": self._limit(text)}))
            text = "Tap the button below."
        template = {"attachment": {"type": "template", "payload": {
            "template_type": "button", "text": text or msg.url_button.title,
            "buttons": [button]}}}
        bodies.append(self._wrap(user_id, template))
        return bodies
