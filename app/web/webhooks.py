"""Meta webhook routes: GET verification handshake and signed POST events."""
from __future__ import annotations

import hmac
import json
import logging

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import PlainTextResponse, Response

from app.channels.base import ChannelAdapter, verify_meta_signature
from app.channels.registry import WEBHOOK_CHANNELS, ChannelRegistry, build_adapters
from app.container import Container
from app.contracts import Channel, IncomingMessage
from app.core.locks import user_lock
from app.web.deps import get_container

log = logging.getLogger(__name__)

router = APIRouter()

MAX_BODY_BYTES = 1_000_000
EVENT_RECEIVED = "EVENT_RECEIVED"


def adapters_for(container: Container) -> dict[Channel, ChannelAdapter]:
    """The registry's adapters, or a cached set when a stub notifier is in use (tests, CLI)."""
    if isinstance(container.notifier, ChannelRegistry):
        return container.notifier.adapters
    cached = getattr(container, "_webhook_adapters", None)
    if cached is None:
        cached = build_adapters(container.settings, container.http)
        object.__setattr__(container, "_webhook_adapters", cached)
    return cached


def _adapter(container: Container, channel: str) -> ChannelAdapter | None:
    try:
        ch = Channel(channel)
    except ValueError:
        return None
    if ch not in WEBHOOK_CHANNELS:
        return None
    adapter = adapters_for(container).get(ch)
    if adapter is None or not adapter.enabled or not adapter.meta_webhook:
        return None
    return adapter


async def process_message(container: Container, msg: IncomingMessage) -> None:
    """Handle one inbound message under the per-user lock; never raises."""
    try:
        adapter = adapters_for(container).get(msg.channel)
        async with user_lock(msg.channel, msg.user_id):
            if adapter is not None:
                await adapter.mark_read(msg)
            replies = await container.engine.handle(msg)   # engine filters duplicates
            if replies:
                await container.notifier.send(msg.channel, msg.user_id, replies)
    except Exception:
        log.exception("processing %s message %s failed", msg.channel, msg.message_id)


@router.get("/webhooks/{channel}")
async def verify_webhook(channel: str, request: Request) -> Response:
    container = get_container(request)
    if _adapter(container, channel) is None:
        return PlainTextResponse("Not found", status_code=404)
    params = request.query_params
    mode = params.get("hub.mode", "")
    token = params.get("hub.verify_token", "")
    challenge = params.get("hub.challenge", "")
    expected = container.settings.meta_verify_token
    if mode == "subscribe" and expected and hmac.compare_digest(token.encode(), expected.encode()):
        log.info("%s webhook verified", channel)
        return PlainTextResponse(challenge)
    log.warning("%s webhook verification refused", channel)
    return PlainTextResponse("Forbidden", status_code=403)


@router.post("/webhooks/{channel}")
async def receive_webhook(channel: str, request: Request,
                          background: BackgroundTasks) -> Response:
    container = get_container(request)
    adapter = _adapter(container, channel)
    if adapter is None:
        return PlainTextResponse("Not found", status_code=404)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        return PlainTextResponse("Payload too large", status_code=413)
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        return PlainTextResponse("Payload too large", status_code=413)
    if not verify_meta_signature(adapter.app_secret(), raw,
                                 request.headers.get("x-hub-signature-256")):
        log.warning("%s webhook: bad or missing signature", channel)
        return PlainTextResponse("Forbidden", status_code=403)
    try:
        payload = json.loads(raw)
    except ValueError:
        log.warning("%s webhook: body is not JSON", channel)
        return PlainTextResponse("Bad request", status_code=400)
    try:
        messages = adapter.parse(payload)
    except Exception:
        log.exception("%s webhook: parse failed", channel)
        messages = []
    for msg in messages:
        background.add_task(process_message, container, msg)
    return PlainTextResponse(EVENT_RECEIVED)
