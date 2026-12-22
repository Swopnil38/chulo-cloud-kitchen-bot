"""Web store: pages, server pricing, checkout per payment method, liquor rules, tracking,
abuse guards, the tunnel and WhatsApp notices."""
from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.contracts import Channel, OrderStatus, OutgoingMessage, PaymentStatus
from app.core import store as store_mod
from app.core.stubs import LoggingNotifier
from app.db.models import Order
from app.main import create_app
from app.web import store_routes
from app.web.middleware import is_public_path

BASE = "https://order.example.np"
SAME = {"Origin": BASE}
TUNNEL = {"CF-Connecting-IP": "203.0.113.7"}
LATE = datetime(2026, 12, 19, 17, 0, tzinfo=UTC)          # 22:45 in Kathmandu


@pytest.fixture
def container(make_container):
    return make_container(public_base_url=BASE, whatsapp_chat_number="9779812345678",
                          liquor_enabled=True, khalti_secret_key="test-key",
                          notifier=LoggingNotifier())


@pytest.fixture
def web(container):
    with TestClient(create_app(container), base_url=BASE, follow_redirects=False) as client:
        yield client


def token(c) -> str:
    return store_mod.make_form_token(c.settings, datetime.now(UTC))


def checkout(c, **over) -> dict[str, str]:
    body = {"k": token(c), "cart": "MOMO-CHK-STEAM:2", "name": "sita sharma",
            "phone": "+977 980-0000001", "address": "Baneshwor, near Everest Bank",
            "landmark": "opposite the temple", "note": "less spicy", "method": "cod",
            "website": ""}
    body.update(over)
    return {k: v for k, v in body.items() if v is not None}


def orders(c) -> list[Order]:
    with c.session_factory() as db:
        return list(db.scalars(select(Order).order_by(Order.id)).all())


def place(web, c, **over):
    return web.post("/checkout", data=checkout(c, **over), headers=SAME)


# ---------------------------------------------------------------- browsing

def test_home_has_search_doors_chips_popular_and_cards(web) -> None:
    r = web.get("/")
    html = r.text
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=60"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert 'action="/search"' in html and 'data-search-input' in html
    assert 'href="/shop/food"' in html and 'href="/shop/liquor" data-liquor-link' in html
    assert 'id="popular"' in html and 'data-buy="MOMO-CHK-STEAM"' in html
    assert 'class="tabs"' in html and 'href="/orders"' in html and 'href="/profile"' in html
    assert 'rel="manifest" href="/manifest.webmanifest"' in html
    assert 'id="agegate"' in html
    # food on the home page, bottles only behind the Liquor door
    assert 'data-code="BEER-GORKHA-650"' not in html
    # the catalogue for the script cannot close its <script> tag
    data = re.search(r'<script type="application/json" id="store-data">(.*?)</script>', html, re.S)
    assert data and "</" not in data.group(1)


def test_liquor_page_is_gated_and_lists_bottles(web) -> None:
    html = web.get("/shop/liquor").text
    assert 'data-gate="liquor"' in html and "18+ only." in html
    assert 'data-code="BEER-GORKHA-650"' in html and "650 ml, 5% alc" in html
    assert 'data-code="MOMO-CHK-STEAM"' not in html


def test_liquor_disabled_hides_door_and_page(make_container) -> None:
    c = make_container(liquor_enabled=False)
    with TestClient(create_app(c), base_url=BASE) as web:
        assert "/shop/liquor" not in web.get("/").text
        assert web.get("/shop/liquor").status_code == 404
        assert web.get("/p/BEER-GORKHA-650").status_code == 404
        assert "BEER-GORKHA-650" not in web.get("/search?q=beer").text.split('id="store-data"')[0]


def test_liquor_outside_hours_shown_but_not_addable(make_container) -> None:
    c = make_container(liquor_enabled=True, liquor_hours="03:00-03:01")
    with TestClient(create_app(c), base_url=BASE) as web:
        html = web.get("/shop/liquor").text
    assert "Liquor is sold 3:00 AM - 3:01 AM only." in html
    assert re.search(r'data-buy="BEER-GORKHA-650"><button class="add" type="button" data-add '
                     r'disabled', html)


def test_search_is_server_side_too(web) -> None:
    html = web.get("/search", params={"q": "veg momo"}).text
    assert "results for &#34;veg momo&#34;" in html or 'results for "veg momo"' in html
    assert re.search(r'data-code="MOMO-VEG-STEAM" data-search="[^"]*" data-price="\d+">',
                     html)                                                          # shown
    assert re.search(r'data-code="MOMO-CHK-STEAM" data-search="[^"]*" data-price="\d+" hidden>',
                     html)
    empty = web.get("/search", params={"q": "burger"}).text
    assert '<p class="empty" data-no-results>' in empty


def test_product_page(web) -> None:
    html = web.get("/p/MOMO-CHK-JHOL").text
    assert "<h1>Chicken Jhol Momo</h1>" in html and "Rs 260" in html and "<li>spicy</li>" in html
    bottle = web.get("/p/WHSK-BLKCHIM-750").text
    assert 'data-gate="liquor"' in bottle and "ID checked at delivery" in bottle
    assert web.get("/p/NOPE").status_code == 404


def test_manifest_icons_and_service_worker(web) -> None:
    m = web.get("/manifest.webmanifest")
    assert m.headers["content-type"].startswith("application/manifest+json")
    data = m.json()
    assert data["display"] == "standalone" and data["start_url"].startswith("/")
    for icon in data["icons"]:
        r = web.get(icon["src"])
        assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    sw = web.get("/sw.js")
    assert sw.headers["content-type"].startswith("text/javascript")
    assert "__VERSION__" not in sw.text and "chulo-static-" in sw.text
    # only static folders are cached; pages and the quote API never are
    assert "'/static/store/', '/static/icons/', '/static/menu/'" in sw.text
    assert "/api/" not in sw.text.split("var STATIC")[1].split(";")[0]


# ---------------------------------------------------------------- quote (server pricing)

def test_quote_prices_from_the_menu(web) -> None:
    q = web.get("/api/store/quote", params={"items": "MOMO-CHK-STEAM:2,DRK-COKE:1"}).json()
    assert q["subtotal"] == 520 and q["delivery_fee"] == 100 and q["total"] == 620
    assert q["to_free_delivery"] == 1480 and q["can_checkout"] and q["cart_ok"]
    assert [m["id"] for m in q["methods"]] == ["cod", "esewa", "khalti", "fonepay"]


def test_quote_drops_unknown_items_and_caps_quantities(web) -> None:
    q = web.get("/api/store/quote", params={"items": "FAKE-ITEM:3,MOMO-CHK-STEAM:999,x;y"}).json()
    assert q["removed"] == ["FAKE-ITEM"] and q["cart_ok"] is False
    assert q["lines"][0]["qty"] == 20


def test_quote_minimum_and_liquor_flags(web) -> None:
    small = web.get("/api/store/quote", params={"items": "DRK-WATER:1"}).json()
    assert not small["can_checkout"] and "Minimum order is Rs 300" in small["problems"][0]
    beer = web.get("/api/store/quote", params={"items": "BEER-GORKHA-650:1"}).json()
    assert beer["has_liquor"] and beer["can_checkout"] and beer["min_age"] == 18


def test_parse_cart_limits() -> None:
    q, ok = store_mod.parse_cart(",".join(f"A{i:02d}:1" for i in range(20)))
    assert len(q) == 15 and not ok
    assert store_mod.parse_cart("AB:0,CD:2,CD:3") == ({"CD": 5}, True)
    assert store_mod.parse_cart("x" * 2000) == ({}, False)


# ---------------------------------------------------------------- checkout per payment method

def test_cod_checkout_confirms_and_notifies(web, container) -> None:
    r = place(web, container)
    assert r.status_code == 303
    [order] = orders(container)
    assert r.headers["location"].startswith(f"/track/{order.order_ref}?t=")
    assert r.headers["location"].endswith("&placed=1")
    assert order.channel == "web" and order.channel_user_id == "9800000001"
    assert order.status == OrderStatus.CONFIRMED.value
    assert order.payment_status == PaymentStatus.COD_DUE.value
    assert order.total == 540 and order.customer_name == "Sita Sharma"
    assert order.address == "Baneshwor, near Everest Bank (near opposite the temple)"
    assert order.note == "less spicy" and not order.age_check
    [(channel, user, msgs)] = container.notifier.sent
    assert (channel, user) == (Channel.WEB, "9800000001")
    assert order.order_ref in msgs[0].text and "/track/" in msgs[0].text
    assert msgs[0].url_button is not None and not msgs[0].options
    page = web.get(r.headers["location"])
    assert page.status_code == 200 and "Order placed." in page.text and "data-placed" in page.text
    assert page.headers["cache-control"] == "no-store"


def test_esewa_checkout_waits_for_payment(web, container) -> None:
    r = place(web, container, method="esewa")
    [order] = orders(container)
    assert order.status == OrderStatus.AWAITING_PAYMENT.value
    html = web.get(r.headers["location"]).text
    assert f'href="{BASE}/pay/esewa/start/{order.order_ref}?t=' in html
    assert "Pay Rs 540 with eSewa" in html


def test_khalti_checkout_links_to_pay_page(web, container) -> None:
    r = place(web, container, method="khalti")
    [order] = orders(container)
    assert order.payment_method == "khalti"
    assert f"/pay/khalti/start/{order.order_ref}" in web.get(r.headers["location"]).text


def test_fonepay_checkout_shows_qr_and_claim(web, container) -> None:
    r = place(web, container, method="fonepay")
    [order] = orders(container)
    assert order.payment_status == PaymentStatus.PENDING.value
    loc = r.headers["location"].replace("&placed=1", "")
    html = web.get(loc).text
    assert 'src="/pay/fonepay/qr.png"' in html and "I have paid" in html
    t = loc.split("t=")[1]
    claim = web.post(f"/track/{order.order_ref}/paid?t={t}", headers=SAME)
    assert claim.status_code == 303
    assert orders(container)[0].payment_claimed
    assert "checking your payment" in web.get(loc).text
    assert web.post(f"/track/{order.order_ref}/paid?t=bad", headers=SAME).status_code == 403


def test_unavailable_method_is_refused(make_container) -> None:
    c = make_container(public_base_url=BASE, payment_methods="cod")
    with TestClient(create_app(c), base_url=BASE, follow_redirects=False) as web:
        r = place(web, c, method="esewa")
    assert r.status_code == 422 and not orders(c)


def test_field_errors_keep_values(web, container) -> None:
    r = place(web, container, phone="12345", name="", address="x")
    assert r.status_code == 422 and not orders(container)
    assert "Type a Nepali mobile number" in r.text and "Type your name" in r.text
    assert "Type the full address" in r.text and 'value="12345"' in r.text


def test_same_form_twice_places_one_order(web, container) -> None:
    body = checkout(container)
    first = web.post("/checkout", data=body, headers=SAME)
    second = web.post("/checkout", data=body, headers=SAME)
    assert first.headers["location"] == second.headers["location"]
    assert len(orders(container)) == 1 and len(container.notifier.sent) == 1


def test_prices_from_the_form_are_ignored(web, container) -> None:
    place(web, container, cart="MOMO-CHK-STEAM:1,DRK-COKE:2", price="1", total="1",
          subtotal="1")
    [order] = orders(container)
    assert order.subtotal == 220 + 160 and order.total == 480


def test_tampered_cart_is_refused(web, container) -> None:
    assert place(web, container, cart="MOMO-CHK-STEAM:500").status_code == 422
    assert place(web, container, cart="FAKE-ITEM:1,MOMO-CHK-STEAM:2").status_code == 422
    assert place(web, container, cart="").status_code == 422
    assert not orders(container)


def test_below_minimum_is_refused(web, container) -> None:
    r = place(web, container, cart="DRK-WATER:1")
    assert r.status_code == 422 and "Minimum order is Rs 300" in r.text


# ---------------------------------------------------------------- liquor at checkout

def test_liquor_needs_the_age_box(web, container) -> None:
    r = place(web, container, cart="MOMO-CHK-STEAM:1,BEER-GORKHA-650:2")
    assert r.status_code == 422 and "Confirm you are 18 or older" in r.text
    assert not orders(container)
    ok = place(web, container, cart="MOMO-CHK-STEAM:1,BEER-GORKHA-650:2", age="yes")
    assert ok.status_code == 303
    [order] = orders(container)
    assert order.age_check and order.total == 220 + 900 + 100
    msg = container.notifier.sent[0][2][0].text
    assert "keep an ID ready" in msg
    assert "Keep an ID ready" in web.get(ok.headers["location"]).text


def test_liquor_disabled_at_checkout(make_container) -> None:
    c = make_container(public_base_url=BASE, liquor_enabled=False)
    with TestClient(create_app(c), base_url=BASE, follow_redirects=False) as web:
        r = place(web, c, cart="BEER-GORKHA-650:2,MOMO-CHK-STEAM:2", age="yes")
    assert r.status_code == 422 and "no longer available" in r.text and not orders(c)


def test_liquor_outside_hours_at_checkout(web, container) -> None:
    container.settings.liquor_hours = "11:00-22:00"
    container.settings.open_hours = "00:00-00:00"
    container.store.now = lambda: LATE
    r = place(web, container, cart="BEER-GORKHA-650:2", age="yes")
    assert r.status_code == 422 and "Liquor is sold 11:00 AM - 10:00 PM only." in r.text
    assert place(web, container, cart="MOMO-CHK-STEAM:2").status_code == 303


def test_liquor_dry_day_at_checkout(web, container) -> None:
    today = datetime.now(UTC).astimezone(__import__("zoneinfo").ZoneInfo("Asia/Kathmandu"))
    container.settings.liquor_dry_days = today.date().isoformat()
    r = place(web, container, cart="BEER-GORKHA-650:2", age="yes")
    assert r.status_code == 422 and "dry day" in r.text


# ---------------------------------------------------------------- abuse guards

def test_cross_site_post_is_refused(web, container) -> None:
    r = web.post("/checkout", data=checkout(container), headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and not orders(container)
    r = web.post("/checkout", data=checkout(container), headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


def test_forged_or_old_form_token_is_refused(web, container) -> None:
    assert place(web, container, k="abc.123.def").status_code == 400
    old = store_mod.make_form_token(container.settings, datetime(2020, 1, 1, tzinfo=UTC))
    assert place(web, container, k=old).status_code == 400
    assert not orders(container)


def test_honeypot_refuses(web, container) -> None:
    r = place(web, container, website="http://spam.example")
    assert r.status_code == 400 and not orders(container)


def test_rate_limit_per_phone(make_container) -> None:
    c = make_container(public_base_url=BASE, store_max_orders_per_phone_hour=2)
    with TestClient(create_app(c), base_url=BASE, follow_redirects=False) as web:
        codes = [place(web, c).status_code for _ in range(3)]
    assert codes == [303, 303, 429] and len(orders(c)) == 2


def test_refused_checkouts_do_not_use_up_the_phone_limit(make_container) -> None:
    c = make_container(public_base_url=BASE, store_max_orders_per_phone_hour=2)
    with TestClient(create_app(c), base_url=BASE, follow_redirects=False) as web:
        refused = [place(web, c, cart="DRK-WATER:1").status_code for _ in range(3)]
        assert refused == [422, 422, 422]
        assert place(web, c).status_code == 303
    assert len(orders(c)) == 1


def test_rate_limit_per_address(web, container) -> None:
    codes = [place(web, container, phone="98000000" + f"{i:02d}").status_code for i in range(11)]
    assert codes.count(429) == 1 and codes[-1] == 429


def test_quote_rate_limit(web, container) -> None:
    store_routes._limits(container).quotes.limit = 2
    codes = [web.get("/api/store/quote?items=DRK-COKE:1").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_store_switched_off(make_container) -> None:
    c = make_container(public_base_url=BASE, web_store_enabled=False,
                       whatsapp_chat_number="9779812345678")
    with TestClient(create_app(c), base_url=BASE, follow_redirects=False) as web:
        home = web.get("/").text
        assert 'data-buy="' not in home and "Online orders are paused" in home
        assert web.get("/cart").status_code == 303 and web.get("/checkout").status_code == 303
        assert place(web, c).status_code == 404


# ---------------------------------------------------------------- tracking and lookup

def test_tracking_needs_the_signed_token(web, container) -> None:
    place(web, container)
    [order] = orders(container)
    assert web.get(f"/track/{order.order_ref}").status_code == 404
    assert web.get(f"/track/{order.order_ref}?t=0000000000000000").status_code == 404
    good = web.get(store_mod.track_path(container.settings, order.order_ref))
    assert good.status_code == 200
    assert '<meta http-equiv="refresh" content="20">' in good.text
    assert 'class="done"' in good.text and 'aria-current="step"' in good.text


def test_tracking_follows_kitchen_status(web, container) -> None:
    import asyncio
    place(web, container)
    [order] = orders(container)
    url = store_mod.track_path(container.settings, order.order_ref)
    for status in (OrderStatus.PREPARING, OrderStatus.READY, OrderStatus.OUT_FOR_DELIVERY,
                   OrderStatus.DELIVERED):
        asyncio.run(container.orders.set_status(order.id, status))
    html = web.get(url).text
    assert "Delivered. Enjoy!" in html and "http-equiv" not in html   # final: no refresh
    # the kitchen's status changes reached the customer per NOTIFY_STATUSES_WEB
    texts = [m.text for ch, _u, msgs in container.notifier.sent[1:] for m in msgs]
    assert len(texts) == 2 and all(ch is Channel.WEB for ch, _u, _m in container.notifier.sent)


def test_lookup_by_ref_and_phone(web, container) -> None:
    place(web, container)
    [order] = orders(container)
    ok = web.post("/orders/lookup", data={"ref": order.order_ref.lower(), "phone": "9800000001"},
                  headers=SAME)
    assert ok.status_code == 303 and ok.headers["location"].startswith(f"/track/{order.order_ref}")
    bad = web.post("/orders/lookup", data={"ref": order.order_ref, "phone": "9811111111"},
                   headers=SAME)
    assert bad.status_code == 404 and "No order found" in bad.text


def test_lookup_rate_limit(web, container) -> None:
    codes = [web.post("/orders/lookup", data={"ref": "CK-1", "phone": "9800000001"},
                      headers=SAME).status_code for _ in range(11)]
    assert codes[-1] == 429 and codes.count(429) == 1


def test_orders_profile_cart_checkout_pages(web) -> None:
    for path in ("/orders", "/profile", "/cart", "/checkout"):
        r = web.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store", path
        assert '<meta name="robots" content="noindex, nofollow">' in r.text
    co = web.get("/checkout").text
    assert 'name="k"' in co and 'name="website"' in co and 'name="age"' in co


def test_pay_result_links_web_orders_to_tracking(make_container) -> None:
    from app.web.payment_routes import _page
    c = make_container(public_base_url=BASE)
    from app.contracts import PaymentMethod
    from app.core.cart import Cart
    cart = Cart()
    cart.add("MOMO-CHK-STEAM", 2)
    order = c.orders.create_order(channel=Channel.WEB, user_id="9800000001", cart=cart,
                                  name="Sita", phone="9800000001",
                                  address="Baneshwor, near Everest Bank", note=None,
                                  method=PaymentMethod.ESEWA)
    with TestClient(create_app(c), base_url=BASE):
        pass
    from starlette.requests import Request
    req = Request({"type": "http", "method": "GET", "path": "/", "headers": [],
                   "query_string": b""})
    resp = _page(req, c, title="Payment received", message="We have also sent it in the chat.",
                 tone="ok", order=order)
    body = resp.body.decode()
    assert "See your order" in body and "/track/" in body and "Return to WhatsApp" not in body


# ---------------------------------------------------------------- tunnel exposure

@pytest.mark.parametrize("path", ["/", "/shop/food", "/shop/liquor", "/search?q=momo",
                                  "/p/MOMO-CHK-STEAM", "/cart", "/checkout", "/orders",
                                  "/profile", "/manifest.webmanifest", "/sw.js",
                                  "/static/store/store.css", "/static/store/store.js",
                                  "/static/icons/icon-192.png", "/api/store/quote?items=",
                                  "/privacy"])
def test_store_paths_open_through_tunnel(web, path) -> None:
    assert web.get(path, headers=TUNNEL).status_code == 200
    assert is_public_path(path.split("?")[0])


@pytest.mark.parametrize("path", ["/kitchen", "/kitchen/orders/1", "/internal/whatsapp-web/inbound",
                                  "/static/other.css", "/static/store/../../app/config.py",
                                  "/shopx", "/tracking"])
def test_private_paths_stay_hidden(web, path) -> None:
    assert web.get(path, headers=TUNNEL, auth=("kitchen", "test")).status_code == 404


def test_dot_dot_is_never_public() -> None:
    assert not is_public_path("/static/store/../og.png")
    assert not is_public_path("/p//x")


# ---------------------------------------------------------------- WhatsApp routing

async def test_registry_sends_web_notices_to_whatsapp(make_container) -> None:
    from app.channels.registry import ChannelRegistry

    class FakeAdapter:
        enabled = True

        def __init__(self) -> None:
            self.sent: list[tuple[str, OutgoingMessage]] = []

        async def send_detailed(self, user_id, msg):
            from app.channels.base import CallResult
            self.sent.append((user_id, msg))
            return [CallResult("text", True)]

    c = make_container(whatsapp_enabled=True, whatsapp_provider="web_bridge",
                       whatsapp_notify_web_orders=True)
    wa = FakeAdapter()
    reg = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget,
                          adapters={Channel.WHATSAPP: wa})
    from app.contracts import Option
    msg = OutgoingMessage(text="hello", options=[Option("PAY:change", "Other")])
    # a number that never wrote to the QR-linked WhatsApp gets nothing (ban risk)
    assert not await reg.send(Channel.WEB, "9800000001", [msg])
    assert wa.sent == []
    from app.db import repo
    with c.session_factory() as db:
        repo.touch_inbound(db, Channel.WHATSAPP, "9779800000001", reg.clock())
        db.commit()
    assert await reg.send(Channel.WEB, "9800000001", [msg])
    assert wa.sent[0][0] == "9779800000001" and not wa.sent[0][1].options
    reg.settings.whatsapp_notify_web_orders = False
    assert not await reg.send(Channel.WEB, "9800000001", [msg])
    reg.settings.whatsapp_notify_web_orders = True
    assert not await reg.send(Channel.WEB, "12345", [msg])
    assert len(wa.sent) == 1


def test_checkout_has_a_message_for_an_unticked_age_box(web) -> None:
    # store.js stops the form when the 18+ box is not ticked; the reason must be visible
    html = web.get("/checkout").text
    assert re.search(r'<p class="err" id="age-err" role="alert" data-age-err hidden>'
                     r'Tick the box to confirm you are 18 or older\.</p>', html)
