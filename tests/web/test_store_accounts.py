"""Web store: phone login (test mode), sessions, profile, Orders tab, offers and delivery
slots end to end, filter pills and the tunnel paths for the new pages."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import store as store_mod
from app.core.accounts import COOKIE
from app.core.stubs import LoggingNotifier
from app.db.models import Order
from app.main import create_app
from app.web.middleware import is_public_path

BASE = "https://order.example.np"
SAME = {"Origin": BASE}
CROSS = {"Origin": "https://evil.example"}
TUNNEL = {"CF-Connecting-IP": "203.0.113.9"}
PHONE = "9800000011"
# test-mode login is limited to these numbers (TEST_LOGIN_PHONES)
ALLOWED = ",".join([PHONE, *(f"98000001{i:02d}" for i in range(10))])
OFFERS = Path(__file__).resolve().parents[2] / "data" / "offers.yaml"


@pytest.fixture
def container(make_container):
    return make_container(public_base_url=BASE, liquor_enabled=True,
                          notifier=LoggingNotifier(), offers_file=str(OFFERS),
                          test_login_phones=ALLOWED)


@pytest.fixture
def web(container):
    with TestClient(create_app(container), base_url=BASE, follow_redirects=False) as client:
        yield client


def login(web, phone: str = PHONE, next_url: str = "/profile"):
    r = web.post("/login", data={"phone": phone, "next": next_url}, headers=SAME)
    assert r.status_code == 200, r.text
    return web.post("/login/verify", data={"phone": phone, "code": "123456",
                                           "next": next_url}, headers=SAME)


def checkout(c, **over) -> dict[str, str]:
    body = {"k": store_mod.make_form_token(c.settings, datetime.now(UTC)),
            "cart": "MOMO-CHK-STEAM:2", "name": "sita sharma", "phone": PHONE,
            "address": "Baneshwor, near Everest Bank", "landmark": "blue gate",
            "note": "", "method": "cod", "website": "", "when": "asap"}
    body.update(over)
    return body


def orders(c) -> list[Order]:
    with c.session_factory() as db:
        return list(db.scalars(select(Order).order_by(Order.id)).all())


# ---------------------------------------------------------------- login

def test_login_page_shows_test_code_only_in_test_mode(web, make_container) -> None:
    html = web.get("/login").text
    assert 'action="/login"' in html and "+977" in html
    # the public page never shows the test code; only an allowed number gets the hint
    assert "123456" not in html and "Test mode" not in html
    r = web.post("/login", data={"phone": "98-0000-0011"}, headers=SAME)
    assert "Test mode" in r.text and "123456" in r.text and 'action="/login/verify"' in r.text
    sms = make_container(public_base_url=BASE, otp_mode="sms")
    with TestClient(create_app(sms), base_url=BASE) as client:
        assert "Test mode" not in client.get("/login").text
        r = client.post("/login", data={"phone": PHONE}, headers=SAME)
        assert r.status_code == 429 and "guest" in r.text and "123456" not in r.text


def test_login_rejects_bad_numbers_and_cross_site(web) -> None:
    r = web.post("/login", data={"phone": "12345"}, headers=SAME)
    assert r.status_code == 422 and "Nepali mobile" in r.text
    assert web.post("/login", data={"phone": PHONE}, headers=CROSS).status_code == 403
    assert web.post("/login/verify", data={"phone": PHONE, "code": "123456"},
                    headers=CROSS).status_code == 403


def test_login_sets_a_safe_cookie_and_redirects(web) -> None:
    r = login(web, next_url="/checkout")
    assert r.status_code == 303 and r.headers["location"] == "/checkout"
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=")
    low = cookie.lower()
    assert "httponly" in low and "samesite=lax" in low and "secure" in low
    assert f"max-age={30 * 86400}" in low
    assert web.get("/login").status_code == 303            # already logged in


def test_login_next_cannot_leave_the_site(web) -> None:
    r = login(web, next_url="https://evil.example/")
    assert r.headers["location"] == "/profile"


def test_wrong_codes_then_lockout(web) -> None:
    web.post("/login", data={"phone": PHONE}, headers=SAME)
    for _ in range(4):
        r = web.post("/login/verify", data={"phone": PHONE, "code": "000000"}, headers=SAME)
        assert r.status_code == 422 and "not right" in r.text
    r = web.post("/login/verify", data={"phone": PHONE, "code": "000000"}, headers=SAME)
    assert r.status_code == 429 and "Too many wrong codes" in r.text
    r = web.post("/login/verify", data={"phone": PHONE, "code": "123456"}, headers=SAME)
    assert r.status_code == 429 and COOKIE not in r.headers.get("set-cookie", "")


def test_code_requests_are_rate_limited_per_address(web) -> None:
    codes = [web.post("/login", data={"phone": f"98000001{i:02d}"}, headers=SAME).status_code
             for i in range(10)]
    assert codes[:8] == [200] * 8 and codes[8] == 429


def test_logout_ends_the_session(web) -> None:
    login(web)
    assert "Log out" in web.get("/profile").text
    r = web.post("/logout", headers=SAME)
    assert r.status_code == 303 and "max-age=0" in r.headers["set-cookie"].lower()
    assert "Log in with your mobile number" in web.get("/profile").text


def test_forged_cookie_is_a_guest(web) -> None:
    web.cookies.set(COOKIE, "abc.def")
    assert "Log in with your mobile number" in web.get("/profile").text


def test_test_mode_login_only_for_allowed_numbers(web, container) -> None:
    stranger = "9811111111"
    r = web.post("/login", data={"phone": stranger}, headers=SAME)
    assert r.status_code == 403
    assert "Login is coming soon" in r.text and "guest" in r.text
    assert "123456" not in r.text and 'action="/login/verify"' not in r.text
    # going straight to the verify step does not work either
    r = web.post("/login/verify", data={"phone": stranger, "code": "123456"}, headers=SAME)
    assert r.status_code == 403 and "Login is coming soon" in r.text
    assert COOKIE not in r.headers.get("set-cookie", "")
    assert "123456" not in r.text


def test_test_mode_empty_allowlist_turns_login_off(make_container) -> None:
    c = make_container(public_base_url=BASE)
    assert c.settings.test_login_phones == ""
    with TestClient(create_app(c), base_url=BASE, follow_redirects=False) as client:
        r = client.post("/login", data={"phone": PHONE}, headers=SAME)
        assert r.status_code == 403 and "Login is coming soon" in r.text
        assert "123456" not in r.text
        r = client.post("/login/verify", data={"phone": PHONE, "code": "123456"}, headers=SAME)
        assert r.status_code == 403 and COOKIE not in r.headers.get("set-cookie", "")


def test_allowlist_accepts_any_number_format(make_container) -> None:
    c = make_container(public_base_url=BASE, test_login_phones=" +977-9800000011 , junk")
    assert c.settings.test_login_phone_set == frozenset({PHONE})
    with TestClient(create_app(c), base_url=BASE, follow_redirects=False) as client:
        assert login(client).status_code == 303


# ---------------------------------------------------------------- profile and orders

def test_profile_name_and_addresses(web) -> None:
    login(web)
    r = web.post("/profile/name", data={"name": "Sita Sharma"}, headers=SAME)
    assert r.status_code == 303
    r = web.post("/profile/addresses", data={"label": "Home", "address": "Lazimpat, house 4",
                                             "landmark": "near the embassy"}, headers=SAME)
    assert r.status_code == 303
    html = web.get("/profile").text
    assert "Sita Sharma" in html and "Lazimpat, house 4" in html and "Near near" not in html
    assert web.post("/profile/addresses", data={"address": "x"},
                    headers=SAME).status_code == 422
    aid = re.search(r'/profile/addresses/(\d+)/delete', html).group(1)
    assert web.post(f"/profile/addresses/{aid}/delete", headers=SAME).status_code == 303
    assert "Lazimpat, house 4" not in web.get("/profile").text


def test_profile_posts_need_login_and_same_site(web) -> None:
    assert web.post("/profile/name", data={"name": "X"}, headers=SAME).status_code == 401
    login(web)
    assert web.post("/profile/name", data={"name": "X"}, headers=CROSS).status_code == 403


def test_checkout_prefills_and_saves_the_address(web, container) -> None:
    login(web)
    html = web.get("/checkout").text
    assert f'value="{PHONE}"' in html and "Logged in as" in html
    r = web.post("/checkout", data=checkout(container), headers=SAME)
    assert r.status_code == 303
    profile = web.get("/profile").text
    assert "Baneshwor, near Everest Bank" in profile and "Sita Sharma" in profile


def test_orders_tab_lists_orders_for_the_number(web, container) -> None:
    web.post("/checkout", data=checkout(container), headers=SAME)      # as a guest
    web.post("/checkout", data=checkout(container, phone="9800000099"), headers=SAME)
    login(web)
    html = web.get("/orders").text
    refs = [o.order_ref for o in orders(container)]
    assert refs[0] in html and refs[1] not in html
    assert "The kitchen has your order" in html and "/track/" in html
    assert 'http-equiv="refresh"' in html


def test_guest_pages_still_work(web) -> None:
    assert "data-orders" in web.get("/orders").text
    assert "data-profile" in web.get("/profile").text
    assert "Ordering as a guest" in web.get("/checkout").text


# ---------------------------------------------------------------- offers and slots

def test_home_shows_greeting_offers_and_badges(web) -> None:
    html = web.get("/").text
    assert re.search(r"Good (morning|afternoon|evening)\.", html)
    assert 'id="offers-h"' in html and "Every plate of momo" in html
    assert 'href="/shop/food#momo"' in html and 'href="/p/MOMO-VEG-STEAM"' in html
    assert re.search(r'data-code="MOMO-CHK-STEAM"[^>]*data-offer', html)
    assert '<span class="tag-offer">10% off</span>' in html


def test_quote_api_includes_offer_lines(web) -> None:
    body = web.get("/api/store/quote", params={"items": "MOMO-VEG-STEAM:3"}).json()
    assert body["discount"] == 170 and body["offers"][0]["label"].startswith("Buy 2 get 1")
    assert body["total"] == 510 - 170 + 100


def test_checkout_stores_discount_and_free_delivery(web, container) -> None:
    r = web.post("/checkout", data=checkout(container, cart="THAK-MUT:2"), headers=SAME)
    assert r.status_code == 303
    order = orders(container)[-1]
    assert order.discount == 0 and order.delivery_fee == 0 and order.total == 1300
    assert "Free delivery over Rs 1,200" in order.offer_note
    web.post("/checkout", data=checkout(container, cart="MOMO-CHK-STEAM:2"), headers=SAME)
    order = orders(container)[-1]
    assert order.discount == 44 and order.total == 440 - 44 + 100
    assert order.subtotal - order.discount + order.delivery_fee == order.total
    track = web.get(r.headers["location"]).text
    assert "Free" in track


def test_scheduled_delivery_slot(web, container) -> None:
    from app.core.slots import delivery_slots

    slots = delivery_slots(datetime.now(UTC), container.settings)
    if not slots:
        pytest.skip("no slot left today at this hour")
    html = web.get("/checkout").text
    assert f'<option value="{slots[0].value}"' in html
    r = web.post("/checkout", data=checkout(container, when="later", slot=slots[0].value),
                 headers=SAME)
    assert r.status_code == 303
    order = orders(container)[-1]
    assert order.deliver_at is not None
    assert "Scheduled for" in web.get(r.headers["location"]).text


def test_bad_slot_is_refused(web, container) -> None:
    r = web.post("/checkout", data=checkout(container, when="later", slot="03:00"),
                 headers=SAME)
    assert r.status_code == 422 and "no longer available" in r.text
    assert orders(container) == []


def test_asap_ignores_the_slot_field(web, container) -> None:
    r = web.post("/checkout", data=checkout(container, when="asap", slot="03:00"),
                 headers=SAME)
    assert r.status_code == 303 and orders(container)[-1].deliver_at is None


# ---------------------------------------------------------------- search pills

def test_search_filter_pills_server_side(web) -> None:
    html = web.get("/search", params={"f": "offers"}).text
    assert 'data-filter="offers" aria-current="true"' in html
    assert re.search(r'data-code="MOMO-CHK-STEAM"[^>]*data-offer>', html)
    assert re.search(r'data-code="CHOW-CHK"[^>]*hidden>', html)
    cheap = web.get("/search", params={"f": "under500"}).text
    assert re.search(r'data-code="THAK-MUT"[^>]*hidden>', cheap)
    assert re.search(r'data-code="THAK-CHK" data-search="[^"]*" data-price="480">', cheap)
    assert web.get("/search", params={"f": "nonsense"}).status_code == 200


# ---------------------------------------------------------------- tunnel

@pytest.mark.parametrize("path", ["/login", "/login/verify", "/logout", "/profile/name",
                                  "/profile/addresses", "/profile/addresses/3/delete"])
def test_login_paths_are_public(path) -> None:
    assert is_public_path(path)


def test_login_page_through_tunnel(web) -> None:
    assert web.get("/login", headers=TUNNEL).status_code == 200


@pytest.mark.parametrize("path", ["/loginx", "/profilex", "/internal/whatsapp-web/inbound",
                                  "/kitchen/menu/reload"])
def test_neighbours_stay_private(path) -> None:
    assert not is_public_path(path)


def test_kitchen_board_shows_the_offer_discount_of_a_web_order(web, container) -> None:
    r = web.post("/checkout", data=checkout(container, cart="MOMO-CHK-STEAM:2"), headers=SAME)
    assert r.status_code == 303
    board = web.get("/kitchen", auth=("kitchen", "test")).text
    assert "Offer -Rs 44" in board


def test_tracking_shows_the_discount_with_a_minus_sign_like_the_cart(web, container) -> None:
    r = web.post("/checkout", data=checkout(container, cart="MOMO-CHK-STEAM:2"), headers=SAME)
    track = web.get(r.headers["location"]).text
    assert '<dd class="save">&minus;Rs 44</dd>' in track
