"""Tap-to-order page /o/<token>: menu, checkout form, receipt, security and the tunnel."""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.contracts import Channel, OrderStatus
from app.core.stubs import LoggingNotifier
from app.core.weborder import form_key, make_token, read_token
from app.db import repo
from app.db.models import Order
from app.main import create_app
from app.web.middleware import is_public_path

BASE = "https://order.example.np"
WA = "9779800000001"
TUNNEL = {"CF-Connecting-IP": "203.0.113.7", "Host": "order.example.np"}
SAME = {"Origin": BASE}


@pytest.fixture
def container(make_container):
    return make_container(web_order_enabled=True, public_base_url=BASE,
                          whatsapp_chat_number="9779812345678",
                          payment_methods="cod,esewa,fonepay", notifier=LoggingNotifier())


@pytest.fixture
def web(container):
    with TestClient(create_app(container), base_url=BASE) as client:
        yield client


def new_link(c, user: str = WA, now: datetime | None = None) -> str:
    return make_token(c.settings, Channel.WHATSAPP, user, now or datetime.now(UTC))


def form(c, token: str, **over) -> dict[str, str]:
    link = read_token(c.settings, token, datetime.now(UTC))
    body = {"k": form_key(c.settings, link), "q_MOMO-CHK-STEAM": "2", "q_DRK-COKE": "0",
            "name": "sita sharma", "phone": "98 0000 0001",
            "address": "Baneshwor, near Everest Bank", "note": "", "method": "cod"}
    body.update(over)
    return {k: v for k, v in body.items() if v is not None}


def orders(c) -> list[Order]:
    with c.session_factory() as db:
        return list(db.scalars(select(Order)).all())


# ---------------------------------------------------------------- the page

def test_menu_page(web, container) -> None:
    token = new_link(container)
    r = web.get(f"/o/{token}")
    html = r.text
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-frame-options"] == "DENY"
    # same-origin, not no-referrer: browsers would post the form with "Origin: null"
    assert r.headers["referrer-policy"] == "same-origin"
    assert '<meta name="referrer" content="same-origin">' in html
    assert "Pick your food" in html and container.settings.kitchen_name in html
    for cat in container.menu.available_categories():
        # liquor needs the age check, so it is sold in the store and the chat, not here
        assert (f'href="#c-{cat.id}"' in html) is not cat.is_liquor
    assert 'name="q_MOMO-CHK-STEAM"' in html and "Rs 220" in html
    assert 'class="diet veg"' in html and 'class="diet nonveg"' in html
    assert 'data-fee="100" data-free="2000" data-min="300"' in html
    assert re.search(r'value="cod"\s*checked', html)
    assert 'value="esewa"' in html and 'value="khalti"' not in html    # only enabled methods
    assert 'name="k" value="' in html
    assert 'value="9800000001"' in html                                 # phone from WhatsApp
    assert "<script" in html and "src=" not in html.split("<script")[1].split(">")[0]


def test_returning_customer_and_chat_cart_are_prefilled(web, container) -> None:
    with container.session_factory() as db, db.begin():
        cust = repo.get_or_create_customer(db, Channel.WHATSAPP, WA)
        cust.name, cust.phone, cust.address = "Ram Thapa", "9811111111", "Koteshwor chowk, KTM"
        repo.get_or_create_session(db, Channel.WHATSAPP, WA).cart_json = \
            '[{"code": "DRK-LASSI", "qty": 3}]'
    html = web.get(f"/o/{new_link(container)}").text
    assert 'value="Ram Thapa"' in html and 'value="9811111111"' in html
    assert "Koteshwor chowk, KTM</textarea>" in html
    assert re.search(r'name="q_DRK-LASSI" value="3"', html)
    assert "Filled in from your last order" in html


def test_bad_expired_and_disabled_links(web, container, make_container) -> None:
    assert web.get("/o/nonsense").status_code == 404
    old = new_link(container, now=datetime.now(UTC) - timedelta(hours=3))
    r = web.get(f"/o/{old}")
    assert r.status_code == 410 and "expired" in r.text and "wa.me/9779812345678" in r.text
    off = make_container(public_base_url=BASE)                     # WEB_ORDER_ENABLED=false
    with TestClient(create_app(off), base_url=BASE) as client:
        assert client.get(f"/o/{new_link(off)}").status_code == 404


# ---------------------------------------------------------------- placing

def test_cod_order_end_to_end(web, container) -> None:
    token = new_link(container)
    r = web.post(f"/o/{token}", data=form(container, token, note="Less spicy"), headers=SAME,
                 follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/o/{token}?placed=1"
    [order] = orders(container)
    assert order.status == OrderStatus.CONFIRMED.value and order.total == 540
    assert order.customer_name == "Sita Sharma" and order.phone == "9800000001"
    assert order.source_message_id.startswith("web.")
    # the WhatsApp receipt went to the customer's chat
    [(channel, user, msgs)] = container.notifier.sent
    assert (channel, user) == (Channel.WHATSAPP, WA) and "Order confirmed" in msgs[0].text
    page = web.get(r.headers["location"])
    assert page.status_code == 200 and order.order_ref in page.text
    assert "receipt is on its way" in page.text and "in cash to the rider" in page.text
    assert "2&times;</span>Chicken Steam Momo" in page.text
    # the same link again shows the receipt, never a second order
    assert order.order_ref in web.get(f"/o/{token}").text
    again = web.post(f"/o/{token}", data=form(container, token), headers=SAME,
                     follow_redirects=False)
    assert again.status_code == 303 and len(orders(container)) == 1


def test_esewa_order_shows_the_pay_button(web, container) -> None:
    token = new_link(container)
    r = web.post(f"/o/{token}", data=form(container, token, method="esewa"), headers=SAME)
    assert r.status_code == 200
    assert "/pay/esewa/start/" in r.text and "Waiting for payment" in r.text


def test_fonepay_order_shows_the_qr(web, container) -> None:
    token = new_link(container)
    r = web.post(f"/o/{token}", data=form(container, token, method="fonepay"), headers=SAME)
    assert 'src="/pay/fonepay/qr.png"' in r.text


def test_amounts_come_from_the_menu_not_the_page(web, container) -> None:
    token = new_link(container)
    web.post(f"/o/{token}", data=form(container, token, total="1", price="1",
                                      **{"q_MOMO-CHK-STEAM": "3"}), headers=SAME)
    [order] = orders(container)
    assert order.subtotal == 660 and order.total == 760


@pytest.mark.parametrize("over,needle", [
    ({"name": "1"}, "real name"),
    ({"phone": "12345"}, "Nepali mobile"),
    ({"address": "x"}, "longer address"),
    ({"method": "khalti"}, "not available"),
    ({"q_MOMO-CHK-STEAM": "0"}, "cart is empty"),
    ({"q_MOMO-CHK-STEAM": "25"}, "from 0 to 20"),
    ({"q_MOMO-CHK-STEAM": "-1"}, "from 0 to 20"),
    ({"q_NOT-ON-MENU": "1"}, "no longer available"),
    ({"q_bad code!": "1"}, "could not be placed"),
    ({"q_MOMO-CHK-STEAM": "0", "q_DRK-WATER": "1"}, "Minimum order"),
])
def test_invalid_orders_show_the_form_again(web, container, over, needle) -> None:
    token = new_link(container)
    r = web.post(f"/o/{token}", data=form(container, token, **over), headers=SAME)
    assert r.status_code == 422 and needle in r.text
    assert orders(container) == []
    assert "show('checkout', false)" in r.text                   # opens on the checkout step


def test_too_many_different_dishes(web, container) -> None:
    token = new_link(container)
    codes = [i.code for i in container.menu._items.values()][:16]
    data = form(container, token, **{f"q_{c}": "1" for c in codes})
    r = web.post(f"/o/{token}", data=data, headers=SAME)
    assert r.status_code == 422 and "15" in r.text


# ---------------------------------------------------------------- security

def test_post_needs_the_form_key(web, container) -> None:
    token = new_link(container)
    other = new_link(container)
    for k in (None, "", form(container, other)["k"]):
        r = web.post(f"/o/{token}", data=form(container, token, k=k), headers=SAME)
        assert r.status_code == 403
    assert orders(container) == []


@pytest.mark.parametrize("headers", [{"Origin": "https://evil.example"},
                                     {"Origin": "null"},
                                     {"Referer": "https://evil.example/x"},
                                     {"Sec-Fetch-Site": "cross-site"}])
def test_cross_site_posts_are_refused(web, container, headers) -> None:
    token = new_link(container)
    r = web.post(f"/o/{token}", data=form(container, token), headers=headers)
    assert r.status_code == 403 and orders(container) == []


def test_expired_link_cannot_order(web, container) -> None:
    now = datetime.now(UTC)
    token = new_link(container, now=now - timedelta(minutes=121))
    link = read_token(container.settings, token, now, grace=timedelta(days=1))
    data = form(container, new_link(container), k=form_key(container.settings, link))
    r = web.post(f"/o/{token}", data=data, headers=SAME)
    assert r.status_code == 410 and orders(container) == []


def test_posts_are_rate_limited_per_link(web, container) -> None:
    token = new_link(container)
    codes = [web.post(f"/o/{token}", data=form(container, token, name="1"),
                      headers=SAME).status_code for _ in range(9)]
    assert codes[:8] == [422] * 8 and codes[8] == 429


def test_pages_are_rate_limited_per_address(web, container) -> None:
    token = new_link(container)
    codes = {web.get(f"/o/{token}", headers={"CF-Connecting-IP": "198.51.100.9",
                                              "Host": "order.example.np"}).status_code
             for _ in range(61)}
    assert codes == {200, 429}


def test_big_bodies_are_refused(web, container) -> None:
    token = new_link(container)
    r = web.post(f"/o/{token}", content=b"x" * 20_000, headers={
        **SAME, "Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413


def test_through_the_tunnel(web, container) -> None:
    assert is_public_path("/o/abc.def") and not is_public_path("/o")
    token = new_link(container)
    assert web.get(f"/o/{token}", headers=TUNNEL).status_code == 200
    r = web.post(f"/o/{token}", data=form(container, token),
                 headers={**TUNNEL, "Origin": "https://order.example.np"},
                 follow_redirects=False)
    assert r.status_code == 303
    assert web.get("/kitchen", headers=TUNNEL).status_code == 404
