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


def is_kitchen_path(path: str) -> bool:
    if ".." in path or "//" in path:
        return False
    return path == "/kitchen" or path.startswith("/kitchen/")


class TunnelGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if "cf-connecting-ip" in request.headers and not is_public_path(path):
            # the kitchen board may come through the tunnel when the owner turned it on, and
            # only behind Cloudflare Access (its signed header proves the visitor logged in)
            if not (is_kitchen_path(path) and _kitchen_public(request)
                    and (request.headers.get("cf-access-jwt-assertion")
                         or not _require_access(request))):
                return PlainTextResponse("Not Found", status_code=404)
        return await call_next(request)


def _require_access(request: Request) -> bool:
    container = getattr(request.app.state, "container", None)
    settings = getattr(container, "settings", None)
    return bool(getattr(settings, "kitchen_public_require_access", True))


def _kitchen_public(request: Request) -> bool:
    container = getattr(request.app.state, "container", None)
    settings = getattr(container, "settings", None)
    return bool(getattr(settings, "kitchen_public", False))
