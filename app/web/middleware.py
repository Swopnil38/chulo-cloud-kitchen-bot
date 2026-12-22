"""Tunnel guard: requests arriving through Cloudflare may only reach public paths."""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

# /o/<token> is the tap-to-order page; it inlines its CSS and script, so it needs no /static file
PUBLIC_PREFIXES = ("/webhooks/", "/pay/", "/o/")
# "/" is the customer home page (menu + WhatsApp button), "/privacy" the privacy policy and
# /static/og.png the link-preview image. Nothing else under /static is public.
PUBLIC_EXACT = ("/", "/privacy", "/static/og.png", "/healthz")


def is_public_path(path: str) -> bool:
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)


class TunnelGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if "cf-connecting-ip" in request.headers and not is_public_path(request.url.path):
            return PlainTextResponse("Not Found", status_code=404)
        return await call_next(request)
