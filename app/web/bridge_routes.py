"""Inbound route for the local WhatsApp web bridge (WHATSAPP_PROVIDER=web_bridge).

Only the bridge on the same machine may call it: the request must come from a loopback
address, carry the shared X-Bridge-Token, and never arrive through the tunnel
(TunnelGuardMiddleware answers 404 for every /internal path).
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from app.channels.whatsapp_web import InboundRateLimiter, WhatsAppWebAdapter, token_ok
from app.container import Container
from app.contracts import Channel
from app.web.deps import get_container
from app.web.webhooks import adapters_for, process_message

log = logging.getLogger(__name__)

router = APIRouter()

INBOUND_PATH = "/internal/whatsapp-web/inbound"
MAX_BODY_BYTES = 256_000
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _bridge_adapter(container: Container) -> WhatsAppWebAdapter | None:
    adapter = adapters_for(container).get(Channel.WHATSAPP)
    if isinstance(adapter, WhatsAppWebAdapter) and adapter.enabled:
        return adapter
    return None


def _limiter(container: Container) -> InboundRateLimiter:
    limiter = getattr(container, "_bridge_limiter", None)
    if limiter is None:
        limiter = InboundRateLimiter(container.settings.bridge_max_inbound_per_minute)
        object.__setattr__(container, "_bridge_limiter", limiter)
    return limiter


def _is_loopback(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in LOOPBACK_HOSTS or host.startswith("127.")


@router.post(INBOUND_PATH)
async def bridge_inbound(request: Request, background: BackgroundTasks) -> Response:
    container = get_container(request)
    adapter = _bridge_adapter(container)
    if adapter is None or not _is_loopback(request) or "cf-connecting-ip" in request.headers:
        return PlainTextResponse("Not Found", status_code=404)
    if not token_ok(container.settings.bridge_token, request.headers.get("x-bridge-token")):
        log.warning("whatsapp web bridge: bad or missing token")
        return PlainTextResponse("Forbidden", status_code=403)
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        return PlainTextResponse("Payload too large", status_code=413)
    try:
        payload = json.loads(raw)
    except ValueError:
        return PlainTextResponse("Bad request", status_code=400)
    messages = adapter.parse(payload)
    limiter = _limiter(container)
    accepted = 0
    for msg in messages:
        if not limiter.allow(msg.user_id):
            log.info("whatsapp web: %s is sending too fast; message %s ignored",
                     msg.user_id, msg.message_id)
            continue
        background.add_task(process_message, container, msg)
        accepted += 1
    return JSONResponse({"ok": True, "accepted": accepted})
