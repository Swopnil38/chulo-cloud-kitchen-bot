"""Tunnel guard: requests arriving through Cloudflare may only reach public paths."""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

PUBLIC_PREFIXES = ("/webhooks/", "/pay/")
PUBLIC_EXACT = ("/healthz",)


def is_public_path(path: str) -> bool:
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)


class TunnelGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if "cf-connecting-ip" in request.headers and not is_public_path(request.url.path):
            return PlainTextResponse("Not Found", status_code=404)
        return await call_next(request)
