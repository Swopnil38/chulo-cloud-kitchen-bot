"""Instagram DM adapter (Instagram API with Instagram Login, or via the Facebook Page)."""
from __future__ import annotations

from typing import Any

from app.channels.base import GRAPH_FB, GRAPH_IG, truncate_utf8
from app.channels.messenger import PageMessagingAdapter
from app.contracts import Channel, OutgoingMessage

TEXT_MAX_BYTES = 1000


class InstagramAdapter(PageMessagingAdapter):
    channel = Channel.INSTAGRAM
    webhook_object = "instagram"

    @property
    def enabled(self) -> bool:
        return bool(self.settings.instagram_enabled)

    def app_secret(self) -> str:
        return self.settings.instagram_app_secret_resolved()

    def endpoint(self) -> str:
        host = GRAPH_IG if self.settings.instagram_api_mode == "instagram_login" else GRAPH_FB
        return f"{host}/{self.graph_version}/me/messages"

    @property
    def image_key(self) -> str:  # type: ignore[override]
        # Instagram API with Instagram Login documents `message.attachments` (one object)
        return "attachments" if self.settings.instagram_api_mode == "instagram_login" \
            else "attachment"

    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.instagram_access_token}"}

    def _limit(self, text: str) -> str:
        return truncate_utf8(text, TEXT_MAX_BYTES)

    def _url_bodies(self, user_id: str, text: str, msg: OutgoingMessage) -> list[dict[str, Any]]:
        # Conservative: a plain link is clickable in Instagram DMs; no button template.
        assert msg.url_button is not None
        tail = f"{msg.url_button.title}: {msg.url_button.url}"
        room = TEXT_MAX_BYTES - len(tail.encode("utf-8")) - 2
        head = truncate_utf8(text, max(room, 0)) if text else ""
        body = f"{head}\n\n{tail}" if head else tail
        return [self._wrap(user_id, {"text": truncate_utf8(body, TEXT_MAX_BYTES)})]
