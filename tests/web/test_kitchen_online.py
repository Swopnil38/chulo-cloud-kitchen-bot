"""Kitchen board online (behind Cloudflare Access), its WhatsApp page and the login lockout."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app

AUTH = ("kitchen", "test")
ORIGIN = {"Origin": "http://testserver"}
TUNNEL = {"CF-Connecting-IP": "203.0.113.9"}
ACCESS = {**TUNNEL, "Cf-Access-Jwt-Assertion": "eyJ.test.jwt"}
WEB = {"whatsapp_provider": "web_bridge", "bridge_token": "tok", "whatsapp_enabled": True}


class FakeBridge:
    def __init__(self) -> None:
        self.connected = True
        self.qr = ""
        self.calls: list[tuple[str, str, str]] = []
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        token = request.headers.get("x-bridge-token", "")
        self.calls.append((request.method, request.url.path, token))
        if request.headers.get("x-bridge-token") != "tok" and request.url.path != "/health":
            return httpx.Response(403, json={"ok": False})
        if request.url.path == "/status":
            me = "9779800008591" if self.connected else None
            qr = None if self.connected else (self.qr or None)
            return httpx.Response(200, json={"connected": self.connected, "me": me, "qr": qr})
        if request.url.path == "/logout":
            self.connected, self.qr = False, "data:image/png;base64,AAAA"
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/health":
            return httpx.Response(200, json={"connected": self.connected})
        return httpx.Response(404)


@pytest.fixture
def bridge() -> FakeBridge:
    return FakeBridge()


@pytest.fixture
def make_web(make_container, bridge):
    def _make(**overrides):
        http = httpx.AsyncClient(transport=httpx.MockTransport(bridge))
        c = make_container(http=http, **{**WEB, **overrides})
        return TestClient(create_app(c), follow_redirects=False)
    return _make


# ---------------------------------------------------------------- tunnel gate

def test_kitchen_stays_private_by_default(make_web) -> None:
    with make_web() as web:
        assert web.get("/kitchen", headers=ACCESS, auth=AUTH).status_code == 404
        assert web.get("/kitchen", auth=AUTH).status_code == 200          # on the Mac itself


def test_kitchen_online_needs_cloudflare_access(make_web) -> None:
    with make_web(kitchen_public=True) as web:
        assert web.get("/kitchen", headers=TUNNEL, auth=AUTH).status_code == 404   # no Access
        assert web.get("/kitchen", headers=ACCESS).status_code == 401              # password too
        assert web.get("/kitchen", headers=ACCESS, auth=AUTH).status_code == 200
        assert web.get("/kitchen/whatsapp", headers=ACCESS, auth=AUTH).status_code == 200
        # only the board: other private paths stay hidden even with Access
        assert web.get("/internal/whatsapp-web/inbound", headers=ACCESS).status_code == 404
        assert web.get("/kitchenx", headers=ACCESS, auth=AUTH).status_code == 404
        assert web.get("/kitchen/../internal", headers=ACCESS, auth=AUTH).status_code == 404


def test_kitchen_online_with_password_only(make_web) -> None:
    with make_web(kitchen_public=True, kitchen_public_require_access=False) as web:
        assert web.get("/kitchen", headers=TUNNEL).status_code == 401              # password
        assert web.get("/kitchen", headers=TUNNEL, auth=AUTH).status_code == 200
        assert web.get("/internal/whatsapp-web/inbound", headers=TUNNEL).status_code == 404


def test_wrong_passwords_lock_the_visitor_out(make_web) -> None:
    with make_web(kitchen_public=True) as web:
        for _ in range(10):
            assert web.get("/kitchen", headers=ACCESS, auth=("kitchen", "nope")).status_code == 401
        assert web.get("/kitchen", headers=ACCESS, auth=AUTH).status_code == 429
        other = {**ACCESS, "CF-Connecting-IP": "203.0.113.10"}
        assert web.get("/kitchen", headers=other, auth=AUTH).status_code == 200


# ---------------------------------------------------------------- WhatsApp page

def test_whatsapp_page_shows_the_link_and_disconnects(make_web, bridge) -> None:
    with make_web() as web:
        html = web.get("/kitchen/whatsapp", auth=AUTH).text
        assert "Connected as ...8591" in html and "Yes, disconnect WhatsApp" in html
        assert 'http-equiv="refresh"' not in html
        assert web.post("/kitchen/whatsapp/disconnect", auth=AUTH).status_code == 403   # CSRF
        r = web.post("/kitchen/whatsapp/disconnect", auth=AUTH, headers=ORIGIN)
        assert r.status_code == 303 and r.headers["location"].startswith("/kitchen/whatsapp?msg=")
        assert ("POST", "/logout", "tok") in bridge.calls
        html = web.get("/kitchen/whatsapp", auth=AUTH).text
        assert 'src="data:image/png;base64,AAAA"' in html and "Link a device" in html
        assert 'http-equiv="refresh" content="5"' in html
        assert 'href="/kitchen/whatsapp"' in web.get("/kitchen", auth=AUTH).text   # board pill


def test_whatsapp_page_when_bridge_is_down(make_web, bridge) -> None:
    bridge.down = True
    with make_web() as web:
        assert "bridge is not running" in web.get("/kitchen/whatsapp", auth=AUTH).text
        r = web.post("/kitchen/whatsapp/disconnect", auth=AUTH, headers=ORIGIN)
        assert "err=" in r.headers["location"]


def test_whatsapp_page_needs_login(make_web) -> None:
    with make_web() as web:
        assert web.get("/kitchen/whatsapp").status_code == 401


def test_whatsapp_page_on_cloud_api(make_web) -> None:
    with make_web(whatsapp_provider="cloud_api") as web:
        assert "no QR to scan" in web.get("/kitchen/whatsapp", auth=AUTH).text
