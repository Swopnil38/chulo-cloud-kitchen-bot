"""Rendered pages: brand, status indicators, customer next steps and friendly error pages."""
from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.contracts import PaymentMethod
from app.main import create_app
from app.payments.base import link_token
from app.web import kitchen_routes
from tests.payments.conftest import make_order

AUTH = ("kitchen", "test")
HTML = {"Accept": "text/html,application/xhtml+xml"}


@pytest.fixture(autouse=True)
def _fresh_probe_cache() -> Iterator[None]:
    kitchen_routes._cache.clear()
    yield
    kitchen_routes._cache.clear()


def _client(container) -> TestClient:
    return TestClient(create_app(container), follow_redirects=False)


# ---------------------------------------------------------------- shared shell

@pytest.mark.parametrize("path", ["/kitchen", "/pay/esewa/start/CK-000000-001?t=bad"])
def test_pages_are_self_contained_and_accessible(make_container, path) -> None:
    with _client(make_container()) as web:
        html = web.get(path, auth=AUTH).text
    # no web fonts, CDNs or external stylesheets: the kitchen may be offline
    assert "<link" not in html and "@import" not in html
    assert not re.search(r'(src|href)="https?://(?!wa\.me/)', html)
    assert "prefers-reduced-motion" in html and ":focus-visible" in html
    assert 'class="mark-svg"' in html          # the Chulo stove mark


# ---------------------------------------------------------------- kitchen board

def test_board_shows_heat_and_brand(make_container) -> None:
    c = make_container()
    order = make_order(c, PaymentMethod.COD)
    asyncio.run(c.orders.confirm_cod(order.id))
    with _client(c) as web:
        html = web.get("/kitchen", auth=AUTH).text
    assert 'data-heat="cool"' in html
    assert "Kitchen board," in html
    assert ".badge-handoff" in html            # style ready for the talk-to-staff flag


def test_board_whatsapp_pill_off_when_disabled(make_container) -> None:
    with _client(make_container()) as web:
        html = web.get("/kitchen", auth=AUTH).text
    assert 'data-wa="off"' in html and "WhatsApp: off" in html


def test_board_whatsapp_pill_cloud_api(make_container) -> None:
    c = make_container(whatsapp_enabled=True, whatsapp_access_token="t",
                       whatsapp_phone_number_id="1")
    with _client(c) as web:
        html = web.get("/kitchen", auth=AUTH).text
    assert 'data-wa="ok"' in html and "WhatsApp: Cloud API" in html


@pytest.mark.parametrize(("reply", "state", "text"), [
    (httpx.Response(200, json={"connected": True, "me": "9779800000000"}), "ok", "connected"),
    (httpx.Response(200, json={"connected": False}), "warn", "not linked"),
    (httpx.ConnectError("refused"), "bad", "bridge not running"),
])
def test_board_whatsapp_pill_follows_the_bridge(make_container, reply, state, text) -> None:
    c = make_container(whatsapp_enabled=True, whatsapp_provider="web_bridge",
                       bridge_token="x", bridge_url="http://127.0.0.1:3999")
    with respx.mock(assert_all_called=False) as mock, _client(c) as web:
        mock.route(host="testserver").pass_through()
        route = mock.get("http://127.0.0.1:3999/health")
        if isinstance(reply, Exception):
            route.mock(side_effect=reply)
        else:
            route.mock(return_value=reply)
        html = web.get("/kitchen", auth=AUTH).text
    assert f'data-wa="{state}"' in html and text in html
    assert "Free replies" not in html          # the bridge has no Meta quota


def test_order_detail_shows_status_chip_and_back_link(make_container) -> None:
    c = make_container()
    order = make_order(c, PaymentMethod.COD)
    asyncio.run(c.orders.confirm_cod(order.id))
    with _client(c) as web:
        html = web.get(f"/kitchen/orders/{order.id}", auth=AUTH).text
    assert f'href="/kitchen#o{order.id}"' in html
    assert 'data-s="confirmed"' in html and '<span class="status">New</span>' in html
    assert '<tr class="total">' in html


# ---------------------------------------------------------------- customer pages

def _replaced_link_page(c) -> str:
    order = make_order(c, PaymentMethod.ESEWA)
    with _client(c) as web:
        r = web.get(f"/pay/khalti/start/{order.order_ref}",
                    params={"t": link_token("test", order.order_ref)})
    assert "Link replaced" in r.text
    return r.text


def test_pay_page_shows_kitchen_order_amount_and_whatsapp_button(make_container) -> None:
    c = make_container(kitchen_name="Chulo Test Kitchen", kitchen_phone="9812345678",
                       whatsapp_chat_number="+977 981-2345678")
    html = _replaced_link_page(c)
    assert "Chulo Test Kitchen" in html
    assert re.search(r'<dd class="ref">CK-\d{6}-\d{3}</dd>', html)
    assert '<dd class="amt">Rs 540</dd>' in html
    assert 'href="https://wa.me/9779812345678"' in html and "Return to WhatsApp" in html
    assert 'href="tel:9812345678"' in html
    assert 'data-tone="error"' in html


def test_pay_page_without_chat_number_has_no_whatsapp_button(make_container) -> None:
    html = _replaced_link_page(make_container())
    assert "wa.me" not in html and "Return to WhatsApp" not in html
    assert "return to the chat" in html


def test_esewa_redirect_shows_receipt(make_container) -> None:
    c = make_container()
    order = make_order(c, PaymentMethod.ESEWA)
    with _client(c) as web:
        html = web.get(f"/pay/esewa/start/{order.order_ref}",
                       params={"t": link_token("test", order.order_ref)}).text
    assert f'<dd class="ref">{order.order_ref}</dd>' in html
    assert "Rs 540" in html and "Opening eSewa" in html


# ---------------------------------------------------------------- error pages

def test_kitchen_404_is_a_page_for_browsers_and_json_for_clients(make_container) -> None:
    with _client(make_container()) as web:
        page = web.get("/kitchen/orders/9999", auth=AUTH, headers=HTML)
        api = web.get("/kitchen/orders/9999", auth=AUTH)
    assert page.status_code == 404 and page.headers["content-type"].startswith("text/html")
    assert "This order or page does not exist" in page.text
    assert 'href="/kitchen"' in page.text
    assert api.status_code == 404 and api.json() == {"detail": "Order not found"}


def test_kitchen_401_page_keeps_the_login_challenge(make_container) -> None:
    with _client(make_container()) as web:
        r = web.get("/kitchen", headers=HTML)
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Basic")
    assert "Sign in to see the kitchen board" in r.text
    assert r.headers["cache-control"] == "no-store"


def test_csrf_block_explains_what_to_do(make_container) -> None:
    with _client(make_container()) as web:
        r = web.post("/kitchen/menu/reload", auth=AUTH,
                     headers={**HTML, "Origin": "http://evil.example"})
    assert r.status_code == 403 and "That button press was blocked" in r.text


def test_customer_404_page(make_container) -> None:
    with _client(make_container()) as web:
        r = web.get("/pay/nothing-here", headers=HTML)
    assert r.status_code == 404 and "This link does not work" in r.text
    assert "Order payment" in r.text           # customer shell, not the kitchen one


def test_server_error_page(make_container) -> None:
    app = create_app(make_container())

    @app.get("/kitchen-boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    with TestClient(app, raise_server_exceptions=False) as web:
        page = web.get("/kitchen-boom", headers=HTML)
        plain = web.get("/kitchen-boom")
    assert page.status_code == 500 and "The board hit an error" in page.text
    assert "boom" not in page.text             # no internals shown
    assert plain.status_code == 500 and plain.text == "Internal Server Error"


def test_non_html_paths_keep_default_errors(make_container) -> None:
    with _client(make_container()) as web:
        r = web.get("/does-not-exist", headers=HTML)
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
