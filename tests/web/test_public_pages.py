"""Public customer pages: home ("/"), privacy policy, and what the tunnel lets through."""
from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.core.menu import Menu
from app.main import create_app
from app.web import public_routes
from app.web.middleware import is_public_path

TUNNEL = {"CF-Connecting-IP": "203.0.113.7"}


def _get(container, path: str, **kw):
    with TestClient(create_app(container)) as web:
        return web.get(path, **kw)


# ---------------------------------------------------------------- home page

def test_home_shows_menu_terms_and_order_button(make_container) -> None:
    c = make_container(whatsapp_chat_number="+977 981-2345678", kitchen_name="Chitrakala Kitchen")
    resp = _get(c, "/")
    html = resp.text
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "public, max-age=60"
    assert '<h1 class="sr-only">Chitrakala Kitchen</h1>' in html
    assert 'href="https://wa.me/9779812345678?text=hi"' in html
    for cat in c.menu.available_categories():
        if not cat.is_liquor:            # bottles live on /shop/liquor
            assert f'href="/shop/food?c={cat.id}"' in html   # category bubbles
    assert "Chicken Steam Momo" in html and "Rs 220" in html
    food = _get(c, "/shop/food").text                                   # full menu with marks
    assert 'class="diet veg"' in food and 'class="diet nonveg"' in food
    assert 'href="/shop/food"' in html and 'data-search-input' in html
    assert "Rs 100" in html and "Rs 2,000" in html and "Rs 300" in html  # fee, free, minimum
    assert "Kathmandu valley Ring Road" in html                         # area from faq.md
    assert 'data-open="yes"' in html and "Open now" in html
    assert 'href="/privacy"' in html and "Powered by Chulo" in html


def test_home_meta_tags_and_self_contained(make_container) -> None:
    c = make_container(public_base_url="https://order.example.com")
    html = _get(c, "/").text
    assert '<meta property="og:image" content="https://order.example.com/static/og.png">' in html
    assert '<meta property="og:url" content="https://order.example.com/">' in html
    assert 'name="description"' in html and 'rel="icon" href="data:image/svg+xml' in html
    assert '<meta name="robots" content="index, follow">' in html
    # no web fonts, CDNs or external scripts/styles
    assert "@import" not in html
    assert not re.search(r'(src|href)="https?://(?!wa\.me/|order\.example\.com/)', html)
    assert 'href="/static/store/store.css?v=' in html and 'src="/static/store/store.js?v=' in html
    assert "prefers-reduced-motion" in html and ":focus-visible" in html


def test_home_hides_unavailable_items(make_container) -> None:
    c = make_container()
    item = c.menu.available_items("momo")[0]
    data = {"currency": "NPR", "categories": [
        {"id": cat.id, "title": cat.title, "items": [
            {"code": i.code, "name": i.name, "price": i.price, "veg": i.veg,
             "available": i.code != item.code} for i in cat.items]}
        for cat in c.menu.categories]}
    c.reload_menu(Menu.from_dict(data))
    for page in ("/", "/shop/food"):
        assert f'data-code="{item.code}"' not in _get(c, page).text
    assert 'data-code="MOMO-BUFF-STEAM"' in _get(c, "/shop/food").text


def test_home_without_whatsapp_number(make_container) -> None:
    html = _get(make_container(whatsapp_chat_number=""), "/").text
    assert "wa.me" not in html
    assert 'data-whatsapp="off"' in html
    assert 'href="tel:9800000000"' in html


def test_home_closed_state(make_container) -> None:
    c = make_container(open_hours="03:00-03:01")
    html = _get(c, "/").text
    assert 'data-open="no"' in html and "Closed now" in html
    assert 'class="pill off"' in html


@pytest.mark.parametrize(("utc", "hours", "is_open", "line"), [
    ("2026-12-22T06:00", "10:00-21:30", True, "Taking orders until 9:30 PM"),    # 11:45 NPT
    ("2026-12-22T01:00", "10:00-21:30", False, "Opens today at 10:00 AM"),       # 06:45 NPT
    ("2026-12-22T17:00", "10:00-21:30", False, "Opens tomorrow at 10:00 AM"),    # 22:45 NPT
    ("2026-12-22T17:00", "18:00-02:00", True, "Taking orders until 2:00 AM"),    # spans midnight
    ("2026-12-22T17:00", "00:00-00:00", True, "Taking orders all day"),
])
def test_open_state(make_container, utc, hours, is_open, line) -> None:
    c = make_container(open_hours=hours)
    now = datetime.fromisoformat(utc).replace(tzinfo=UTC)
    state = public_routes.open_state(c, now)
    assert (state.is_open, state.line) == (is_open, line)


def test_home_lists_only_available_payment_methods(make_container) -> None:
    html = _get(make_container(payment_methods="cod,khalti"), "/").text  # no Khalti key
    assert "Cash on delivery" in html and "Khalti" not in html


def test_home_head_request(make_container) -> None:
    with TestClient(create_app(make_container())) as web:
        resp = web.head("/")
    assert resp.status_code == 200 and resp.content == b""


# ---------------------------------------------------------------- privacy

def test_privacy_page_renders_policy(make_container) -> None:
    resp = _get(make_container(), "/privacy")
    html = resp.text
    assert resp.status_code == 200 and resp.headers["cache-control"].startswith("public")
    assert "<h1>Privacy Policy</h1>" in html
    assert "<h2>What we collect</h2>" in html and "<li>" in html
    assert '<strong>"delete my data"</strong>' in html


def test_markdown_escapes_html() -> None:
    source = "# T\n\n<script>x</script> **b**\n\n- one\n  two\n"
    title, body = public_routes.markdown_to_html(source)
    assert title == "T"
    assert "<script>" not in body and "&lt;script&gt;" in body and "<strong>b</strong>" in body
    assert "<li>one two</li>" in body


# ---------------------------------------------------------------- tunnel exposure

@pytest.mark.parametrize("path", ["/", "/privacy", "/static/og.png", "/healthz"])
def test_public_pages_open_through_tunnel(make_container, path) -> None:
    resp = _get(make_container(), path, headers=TUNNEL)
    assert resp.status_code == 200
    assert is_public_path(path)


@pytest.mark.parametrize("path", ["/kitchen", "/kitchen/orders/1", "/internal/whatsapp-web/inbound",
                                  "/static/other.css", "/privacy/x", "/menu"])
def test_private_paths_stay_hidden_through_tunnel(make_container, path) -> None:
    resp = _get(make_container(), path, headers=TUNNEL, auth=("kitchen", "test"))
    assert resp.status_code == 404
    assert not is_public_path(path)


def test_og_image_is_a_small_png() -> None:
    from app.main import STATIC_DIR
    data = (STATIC_DIR / "og.png").read_bytes()
    assert data.startswith(b"\x89PNG") and len(data) < 300_000
