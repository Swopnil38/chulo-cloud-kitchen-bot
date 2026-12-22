"""Tap-to-order links (signing, expiry) and the engine's link message and web checkout."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.contracts import Channel, ConvState, IncomingMessage, OrderStatus, PaymentMethod
from app.core.weborder import (
    LinkError,
    SlidingWindowLimiter,
    WebOrderError,
    WebOrderRequest,
    form_key,
    link_secret,
    make_token,
    read_token,
    valid_item_code,
)
from app.db.models import ConversationSession

NOW = datetime(2026, 12, 22, 8, 0, tzinfo=UTC)
WA = "9779800000001"


# ---------------------------------------------------------------- tokens

def test_token_round_trip(settings) -> None:
    token = make_token(settings, Channel.WHATSAPP, WA, NOW)
    link = read_token(settings, token, NOW + timedelta(minutes=119))
    assert (link.channel, link.user_id) == (Channel.WHATSAPP, WA)
    assert link.expires_at == NOW + timedelta(minutes=120)
    assert link.source_id == f"web.{link.nonce}" and len(link.nonce) == 12
    assert len(token) < 120 and "/" not in token and "+" not in token


def test_every_link_is_new(settings) -> None:
    a, b = (read_token(settings, make_token(settings, Channel.WHATSAPP, WA, NOW), NOW)
            for _ in range(2))
    assert a.nonce != b.nonce


def test_expired_link(settings) -> None:
    token = make_token(settings, Channel.WHATSAPP, WA, NOW)
    with pytest.raises(LinkError) as exc:
        read_token(settings, token, NOW + timedelta(minutes=121))
    assert exc.value.reason == "expired"
    # the receipt may still be read for a while
    assert read_token(settings, token, NOW + timedelta(hours=5), grace=timedelta(days=1))


@pytest.mark.parametrize("mangle", [
    lambda t: t[:-1] + ("A" if t[-1] != "A" else "B"),       # signature changed
    lambda t: "x" + t,                                        # body changed
    lambda t: t.replace(".", ""),                             # no signature
    lambda t: t + ".x",                                       # extra part
    lambda t: "",
    lambda t: "a" * 500,
    lambda t: "!!!." + t.split(".")[1],
])
def test_forged_or_broken_links_are_refused(settings, mangle) -> None:
    token = make_token(settings, Channel.WHATSAPP, WA, NOW)
    with pytest.raises(LinkError) as exc:
        read_token(settings, mangle(token), NOW)
    assert exc.value.reason == "invalid"


def test_another_customer_cannot_be_put_in_a_link(settings) -> None:
    import base64
    token = make_token(settings, Channel.WHATSAPP, WA, NOW)
    body, sig = token.split(".")
    raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()
    other = base64.urlsafe_b64encode(raw.replace(WA, "9779800000002").encode()).decode()
    with pytest.raises(LinkError):
        read_token(settings, other.rstrip("=") + "." + sig, NOW)


def test_secret_comes_from_config(settings) -> None:
    token = make_token(settings, Channel.WHATSAPP, WA, NOW)
    other = settings.model_copy(update={"app_secret_key": "different"})
    with pytest.raises(LinkError):
        read_token(other, token, NOW)
    explicit = settings.model_copy(update={"web_order_secret": "s3cret"})
    assert link_secret(explicit) == b"s3cret"
    assert link_secret(settings) != settings.app_secret_key.encode()   # derived, not reused
    assert form_key(settings, read_token(settings, token, NOW)) != form_key(
        settings, read_token(settings, make_token(settings, Channel.WHATSAPP, WA, NOW), NOW))


def test_item_code_and_limiter() -> None:
    assert valid_item_code("MOMO-CHK-STEAM") and not valid_item_code("x y")
    assert not valid_item_code("A" * 41) and not valid_item_code("")
    lim = SlidingWindowLimiter(2, window=10)
    assert lim.allow("a", 0) and lim.allow("a", 1) and not lim.allow("a", 2)
    assert lim.allow("a", 11) and lim.allow("b", 2)


def test_web_order_channels(settings) -> None:
    s = settings.model_copy(update={"web_order_enabled": True})
    assert s.web_order_for(Channel.WHATSAPP) and not s.web_order_for(Channel.MESSENGER)
    assert not settings.web_order_for(Channel.WHATSAPP)          # off in the test baseline
    prod = s.model_copy(update={"app_env": "prod", "public_base_url": "http://localhost:8000"})
    assert not prod.web_order_for(Channel.WHATSAPP)               # no plain-http links in prod


# ---------------------------------------------------------------- engine: link message

def _msg(text: str, n: int, user: str = WA) -> IncomingMessage:
    return IncomingMessage(channel=Channel.WHATSAPP, user_id=user, message_id=f"m{n}",
                           kind="text", text=text)


@pytest.fixture
def web(make_container):
    return make_container(web_order_enabled=True, public_base_url="https://order.example.np")


async def test_greeting_sends_the_link_first(web) -> None:
    link, greeting = await web.engine.handle(_msg("hi", 1))
    assert "https://order.example.np/o/" in link.text and "2 hours" in link.text
    assert not link.options and greeting.options
    token = link.text.split("/o/")[1].split()[0]
    assert read_token(web.settings, token, datetime.now(UTC)).user_id == WA


async def test_menu_right_after_does_not_repeat_the_link(web) -> None:
    await web.engine.handle(_msg("hi", 1))
    [menu] = await web.engine.handle(_msg("menu", 2))
    assert "/o/" not in menu.text and menu.options
    [link] = await web.engine.handle(_msg("link", 3))           # asked for: always fresh
    assert "/o/" in link.text


async def test_menu_sends_the_link_when_none_was_sent(web) -> None:
    link, menu = await web.engine.handle(_msg("menu", 1))
    assert "/o/" in link.text and menu.options


async def test_other_channels_and_disabled_get_no_link(make_container) -> None:
    c = make_container(web_order_enabled=True, web_order_channels="")
    [greeting] = await c.engine.handle(_msg("hi", 1))
    assert "/o/" not in greeting.text
    off = make_container()
    [greeting] = await off.engine.handle(_msg("hi", 2, user="9779800000009"))
    assert "/o/" not in greeting.text


# ---------------------------------------------------------------- engine: web checkout

def _request(c, *, quantities=None, method=PaymentMethod.COD, user=WA) -> WebOrderRequest:
    token = make_token(c.settings, Channel.WHATSAPP, user, datetime.now(UTC))
    link = read_token(c.settings, token, datetime.now(UTC))
    return WebOrderRequest(link=link, quantities=quantities or {"MOMO-CHK-STEAM": 2},
                           name="Sita Sharma", phone="9800000001",
                           address="Baneshwor, near Everest Bank", note="Less spicy",
                           method=method)


def _session(c, user=WA) -> ConversationSession:
    with c.session_factory() as db:
        sess = db.query(ConversationSession).filter_by(channel_user_id=user).one()
        db.expunge(sess)
        return sess


async def test_cod_web_order_is_confirmed_and_the_chat_knows(web) -> None:
    order, created, msgs = await web.engine.place_web_order(_request(web))
    assert created and order.status is OrderStatus.CONFIRMED
    assert order.total == 540 and order.note == "Less spicy"
    assert order.payment_method is PaymentMethod.COD
    assert "Order confirmed" in msgs[0].text
    assert _session(web).state == ConvState.ORDER_PLACED.value
    [status] = await web.engine.handle(_msg("status", 10))
    assert order.order_ref in status.text
    [cancel] = await web.engine.handle(_msg("cancel", 11))
    assert order.order_ref in cancel.text                      # confirmed: staff must cancel


async def test_one_link_places_one_order(web) -> None:
    req = _request(web)
    first, created, _ = await web.engine.place_web_order(req)
    again, created_again, msgs = await web.engine.place_web_order(req)
    assert created and not created_again and msgs == [] and again.id == first.id


async def test_esewa_web_order_waits_for_payment(web) -> None:
    order, _, msgs = await web.engine.place_web_order(_request(web, method=PaymentMethod.ESEWA))
    assert order.status is OrderStatus.AWAITING_PAYMENT
    assert msgs[0].url_button is not None and "/pay/esewa/start/" in msgs[0].url_button.url
    assert _session(web).state == ConvState.AWAITING_PAYMENT.value
    [cancel] = await web.engine.handle(_msg("cancel", 12))
    assert web.orders.get(order.id).status is OrderStatus.CANCELLED


async def test_new_web_order_replaces_an_unpaid_one(web) -> None:
    old, _, _ = await web.engine.place_web_order(_request(web, method=PaymentMethod.ESEWA))
    await web.engine.place_web_order(_request(web))
    assert web.orders.get(old.id).status is OrderStatus.CANCELLED


@pytest.mark.parametrize("quantities,needle", [
    ({"NOPE": 1}, "no longer available"),
    ({"DRK-WATER": 1}, "Minimum order"),
    ({"MOMO-CHK-STEAM": 0}, "cart is empty"),
])
async def test_rules_are_the_chat_rules(web, quantities, needle) -> None:
    with pytest.raises(WebOrderError) as exc:
        await web.engine.place_web_order(_request(web, quantities=quantities))
    assert needle in exc.value.errors["form"]


async def test_closed_kitchen_refuses(make_container) -> None:
    c = make_container(web_order_enabled=True, open_hours="03:00-03:01")
    with pytest.raises(WebOrderError) as exc:
        await c.engine.place_web_order(_request(c))
    assert "closed" in exc.value.errors["form"]


async def test_method_must_be_enabled(make_container) -> None:
    c = make_container(web_order_enabled=True, payment_methods="cod")
    with pytest.raises(WebOrderError) as exc:
        await c.engine.place_web_order(_request(c, method=PaymentMethod.KHALTI))
    assert "method" in exc.value.errors


async def test_quantities_are_capped(web) -> None:
    order, _, _ = await web.engine.place_web_order(_request(web, quantities={"DRK-COKE": 99}))
    assert order.lines[0].qty == 20
