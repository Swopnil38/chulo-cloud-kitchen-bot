"""Tunnel guard: requests arriving through Cloudflare may only reach public paths."""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

# /o/<token> is the tap-to-order page. The web store (app/web/store_routes.py) adds its pages:
# /shop/<section>, /p/<item>, /track/<order>, the cart quote API and its own static folders
# (store CSS/JS, app icons, menu photos). Nothing else under /static is public.
PUBLIC_PREFIXES = ("/webhooks/", "/pay/", "/o/", "/shop/", "/p/", "/track/", "/api/store/",
                   "/profile/", "/static/store/", "/static/icons/", "/static/menu/")
# "/" is the store home (menu, cart, WhatsApp button), "/privacy" the privacy policy and
# /static/og.png the link-preview image; the rest are store pages, phone login and the
# installable-app files
PUBLIC_EXACT = ("/", "/privacy", "/static/og.png", "/healthz", "/search", "/cart", "/checkout",
                "/orders", "/orders/lookup", "/profile", "/manifest.webmanifest", "/sw.js",
                "/login", "/login/verify", "/logout")


def is_public_path(path: str) -> bool:
    if ".." in path or "//" in path:
        return False
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)


class TunnelGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if "cf-connecting-ip" in request.headers and not is_public_path(request.url.path):
            return PlainTextResponse("Not Found", status_code=404)
        return await call_next(request)
