"""WhatsApp web bridge adapter: parsing, numbered-menu rendering, sending and registry rules."""
from __future__ import annotations

import json

import httpx
import pytest

from app.channels.registry import ChannelRegistry, build_adapters
from app.channels.whatsapp import WhatsAppAdapter
from app.channels.whatsapp_web import (
    InboundRateLimiter,
    WhatsAppWebAdapter,
    bridge_user_id,
    numbered_menu,
    render_text,
    token_ok,
)
from app.config import Settings
from app.contracts import Channel, Option, OutgoingMessage, UrlButton
from app.core.budget import MessageBudget
from app.db.base import init_db, make_engine, make_session_factory

TOKEN = "bridge-secret"


@pytest.fixture
def web_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"whatsapp_enabled": True,
                                       "whatsapp_provider": "web_bridge",
                                       "bridge_token": TOKEN,
                                       "whatsapp_web_polls": False,
                                       "bridge_url": "http://127.0.0.1:3001/"})


def adapter_for(settings: Settings, handler=None) -> WhatsAppWebAdapter:
    transport = httpx.MockTransport(handler or (lambda r: httpx.Response(200, json={"ok": True})))
    return WhatsAppWebAdapter(settings, httpx.AsyncClient(transport=transport))


def inbound(**over):
    body = {"message_id": "3EB0ABC", "from": "9779800000001@s.whatsapp.net",
            "phone": "9779800000001", "name": "Sita", "text": "hi",
            "timestamp": 1766400000, "type": "text"}
    body.update(over)
    return body


# ---------------------------------------------------------------- settings / registry

def test_cloud_api_is_the_default(settings: Settings) -> None:
    assert settings.whatsapp_provider == "cloud_api"
    assert settings.whatsapp_metered is True
    assert isinstance(build_adapters(settings, httpx.AsyncClient())[Channel.WHATSAPP],
                      WhatsAppAdapter)


def test_web_bridge_provider_swaps_the_whatsapp_adapter(web_settings: Settings) -> None:
    adapters = build_adapters(web_settings, httpx.AsyncClient())
    wa = adapters[Channel.WHATSAPP]
    assert isinstance(wa, WhatsAppWebAdapter) and wa.enabled
    assert wa.meta_webhook is False
    assert wa.auth_headers() == {"X-Bridge-Token": TOKEN}
    assert wa.endpoint_for({"type": "text"}) == "http://127.0.0.1:3001/send"
    assert wa.endpoint_for({"type": "image"}) == "http://127.0.0.1:3001/send-image"


def test_web_bridge_needs_whatsapp_enabled(web_settings: Settings) -> None:
    off = web_settings.model_copy(update={"whatsapp_enabled": False})
    assert adapter_for(off).enabled is False


def test_prod_validation_for_web_bridge(web_settings: Settings) -> None:
    problems = web_settings.validate_for_prod()
    assert not any("WHATSAPP_ACCESS_TOKEN" in p or "META_APP_SECRET" in p for p in problems)
    no_token = web_settings.model_copy(update={"bridge_token": ""})
    assert any("BRIDGE_TOKEN" in p for p in no_token.validate_for_prod())


# ---------------------------------------------------------------- parse

def test_parse_text(web_settings: Settings) -> None:
    [msg] = adapter_for(web_settings).parse(inbound())
    assert msg.channel is Channel.WHATSAPP and msg.kind == "text" and msg.text == "hi"
    assert msg.user_id == "9779800000001"          # same id as the Cloud API uses
    assert msg.message_id == "waweb.3EB0ABC"
    assert msg.profile_name == "Sita" and msg.timestamp is not None


def test_parse_lid_without_phone_uses_the_jid(web_settings: Settings) -> None:
    [msg] = adapter_for(web_settings).parse(inbound(phone=None, **{"from": "12345678901@lid"}))
    assert msg.user_id == "12345678901@lid"


@pytest.mark.parametrize("body", [
    inbound(message_id=""), inbound(phone=None, **{"from": "1203630@g.us"}),
    inbound(phone="abc", **{"from": "status@broadcast"}), "junk",
])
def test_parse_drops_bad_messages(web_settings: Settings, body) -> None:
    assert adapter_for(web_settings).parse(body) == []


def test_parse_media_is_unsupported(web_settings: Settings) -> None:
    [msg] = adapter_for(web_settings).parse(inbound(type="unsupported", text="", media="audio"))
    assert msg.kind == "unsupported"
    [empty] = adapter_for(web_settings).parse(inbound(text="   "))
    assert empty.kind == "unsupported"


def test_parse_list_of_messages(web_settings: Settings) -> None:
    msgs = adapter_for(web_settings).parse([inbound(), inbound(message_id="X2", text="2")])
    assert [m.text for m in msgs] == ["hi", "2"]


def test_bridge_user_id_and_token() -> None:
    assert bridge_user_id({"phone": "9779800000001"}) == "9779800000001"
    assert bridge_user_id({"phone": "", "from": "99@lid"}) == "99@lid"
    assert bridge_user_id({"from": "x@g.us"}) is None
    assert token_ok("a", "a") and not token_ok("a", "b") and not token_ok("", "")
    assert not token_ok("a", None)


# ---------------------------------------------------------------- render

def test_plain_text(web_settings: Settings) -> None:
    [body] = adapter_for(web_settings).render("9779800000001", OutgoingMessage(text="Hello"))
    assert body == {"type": "text", "to": "9779800000001", "text": "Hello"}


def test_buttons_become_a_numbered_menu(web_settings: Settings) -> None:
    msg = OutgoingMessage(text="Hi! What would you like?", style="buttons",
                          options=[Option("MENU", "View Menu"), Option("STATUS", "Order Status")])
    [body] = adapter_for(web_settings).render("u", msg)
    assert body["text"] == ("Hi! What would you like?\n\n1. View Menu\n2. Order Status\n\n"
                            "_Reply with a number_")


def test_list_with_header_descriptions_and_footer(web_settings: Settings) -> None:
    msg = OutgoingMessage(text="Choose an item", style="list", list_button="Choose item",
                          header="Momo", footer="Prices include VAT",
                          options=[Option("ITEM:A", "Chicken Momo", "Rs 250 · steamed"),
                                   Option("NAV:back", "Back", "Back to categories")])
    [body] = adapter_for(web_settings).render("u", msg)
    assert body["text"].splitlines() == [
        "*Momo*", "", "Choose an item", "", "1. Chicken Momo", "    Rs 250 · steamed",
        "0. Back", "", "_Reply with a number, or 0 to go back_", "", "_Prices include VAT_"]


def test_back_is_zero_and_others_keep_their_engine_index() -> None:
    opts = [Option("CAT:a", "A"), Option("CAT:b", "B"), Option("NAV:back", "Back")]
    lines = numbered_menu(opts).splitlines()
    assert lines[:3] == ["1. A", "2. B", "0. Back"]


def test_header_already_in_text_is_not_repeated() -> None:
    assert render_text(OutgoingMessage(text="*Momo*: choose", header="Momo")).count("Momo") == 1


def test_quantity_choices_are_not_numbered() -> None:
    add = [Option("QTY:1", "1"), Option("QTY:2", "2"), Option("QTY:3", "3")]
    assert numbered_menu(add) == "_Reply with a number (1, 2 or 3)_"
    change = [Option("QTY:1", "1"), Option("QTY:2", "2"), Option("QTY:0", "Remove")]
    assert numbered_menu(change) == "_Reply with a number (1 or 2), or 0 to remove_"


def test_url_button_is_a_plain_link(web_settings: Settings) -> None:
    msg = OutgoingMessage(text="Pay Rs 540 online.", url_button=UrlButton("Pay with eSewa",
                                                                         "https://pay.example/x"),
                          options=[Option("PAY:change", "Other method")])
    [body] = adapter_for(web_settings).render("u", msg)
    assert "Pay with eSewa: https://pay.example/x" in body["text"]
    assert body["text"].endswith("1. Other method\n\n_Reply with a number_")


def test_image_with_short_caption(web_settings: Settings) -> None:
    msg = OutgoingMessage(text="Scan to pay", image_path="/pay/fonepay/qr.png")
    [body] = adapter_for(web_settings).render("u", msg)
    assert body == {"type": "image", "to": "u", "url": "/pay/fonepay/qr.png",
                    "caption": "Scan to pay"}


def test_image_with_options_is_image_then_menu(web_settings: Settings) -> None:
    msg = OutgoingMessage(text="Scan the QR, then tell us.", image_path="data/qr.png",
                          options=[Option("PAID:fonepay", "I have paid"),
                                   Option("PAY:change", "Other method")])
    image, text = adapter_for(web_settings).render("u", msg)
    assert image == {"type": "image", "to": "u", "path": "data/qr.png"}
    assert text["type"] == "text" and "1. I have paid\n2. Other method" in text["text"]


def test_empty_message_renders_nothing(web_settings: Settings) -> None:
    assert adapter_for(web_settings).render("u", OutgoingMessage(text="")) == []


def test_long_text_is_cut(web_settings: Settings) -> None:
    [body] = adapter_for(web_settings).render("u", OutgoingMessage(text="x" * 5000))
    assert len(body["text"]) == 4096


# ---------------------------------------------------------------- send

async def test_send_posts_to_the_bridge_with_the_token(web_settings: Settings) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "id": "OUT"})

    a = adapter_for(web_settings, handler)
    res = await a.send("9779800000001", OutgoingMessage(text="Hi", image_path="/q.png",
                                                        options=[Option("A", "A")]))
    assert res.ok and res.api_calls == 2
    assert [str(r.url) for r in seen] == ["http://127.0.0.1:3001/send-image",
                                          "http://127.0.0.1:3001/send"]
    assert all(r.headers["x-bridge-token"] == TOKEN for r in seen)
    assert json.loads(seen[1].content)["to"] == "9779800000001"


async def test_send_reports_bridge_errors(web_settings: Settings, monkeypatch) -> None:
    monkeypatch.setattr(WhatsAppWebAdapter, "retry_delay", 0.0)
    a = adapter_for(web_settings, lambda r: httpx.Response(503, json={"ok": False}))
    res = await a.send("u", OutgoingMessage(text="Hi"))
    assert not res.ok and res.status_code == 503


# ---------------------------------------------------------------- registry: free, no window

async def test_registry_sends_outside_the_window_and_counts_nothing(web_settings, tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/r.db")
    init_db(engine)
    sf = make_session_factory(engine)
    s = web_settings.model_copy(update={"whatsapp_hard_stop": True, "whatsapp_monthly_free": 0})
    budget = MessageBudget(sf, s)
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    reg = ChannelRegistry(s, http, sf, budget)
    # no inbound message ever recorded: the Cloud API would refuse (24 h window, hard stop)
    ok = await reg.send(Channel.WHATSAPP, "9779800000001",
                        [OutgoingMessage(text="Out for delivery", optional=True)])
    assert ok and len(calls) == 1
    assert budget.used_this_month(Channel.WHATSAPP) == 0
    assert budget.lean_mode(Channel.WHATSAPP) is False
    [wa] = [b for b in budget.status() if b.channel is Channel.WHATSAPP]
    assert wa.free_quota is None and not wa.warn and wa.used == 1


def test_inbound_rate_limiter() -> None:
    lim = InboundRateLimiter(2)
    assert lim.allow("a", 0) and lim.allow("a", 1)
    assert not lim.allow("a", 2)
    assert lim.allow("b", 2)
    assert lim.allow("a", 61)
    assert InboundRateLimiter(0).allow("a")


# ---------------------------------------------------------------- polls (WHATSAPP_WEB_POLLS)

@pytest.fixture
def poll_settings(web_settings: Settings) -> Settings:
    return web_settings.model_copy(update={"whatsapp_web_polls": True})


def test_polls_are_on_by_default() -> None:
    assert Settings(_env_file=None).whatsapp_web_polls is True


def test_choices_become_a_poll_after_the_text(poll_settings: Settings) -> None:
    msg = OutgoingMessage(text="Namaste 🙏\n\nWhat would you like today? Pick an option.",
                          style="buttons",
                          options=[Option("MENU", "View menu"), Option("HANDOFF", "Talk to staff")])
    text, poll = adapter_for(poll_settings).render("9779800000001", msg)
    assert text == {"type": "text", "to": "9779800000001", "text": "Namaste 🙏"}
    assert poll == {"type": "poll", "to": "9779800000001", "selectableCount": 1,
                    "name": "What would you like today? Pick an option.",
                    "options": [{"name": "1. View menu", "id": "MENU"},
                                {"name": "2. Talk to staff", "id": "HANDOFF"}]}


def test_question_only_message_is_just_a_poll_with_the_header(poll_settings: Settings) -> None:
    msg = OutgoingMessage(text="Choose an item:", header="Momo", style="list",
                          options=[Option("ITEM:A", "Chicken Momo", "🔴 Rs 220 · *steamed*"),
                                   Option("NAV:back", "Back", "Back to categories")])
    [poll] = adapter_for(poll_settings).render("u", msg)
    assert poll["name"] == "Momo · Choose an item:"
    assert [o["name"] for o in poll["options"]] == ["1. Chicken Momo · 🔴 Rs 220 · steamed",
                                                    "0. Back"]
    assert poll["options"][1]["id"] == "NAV:back"


def test_statement_text_keeps_the_generic_question(poll_settings: Settings) -> None:
    msg = OutgoingMessage(text="*Your cart*\n2 x Momo\n\nTotal Rs 540", footer="Prices in NPR",
                          url_button=UrlButton("Pay with eSewa", "https://pay.example/x"),
                          options=[Option("CART:checkout", "Checkout"),
                                   Option("CART:edit", "Edit")])
    text, poll = adapter_for(poll_settings).render("u", msg)
    assert text["text"] == ("*Your cart*\n2 x Momo\n\nTotal Rs 540\n\n"
                            "Pay with eSewa: https://pay.example/x\n\n_Prices in NPR_")
    assert poll["name"] == "Tap your choice:"


def test_quantity_poll_keeps_bare_numbers(poll_settings: Settings) -> None:
    msg = OutgoingMessage(text="How many Chicken Momo?", options=[
        Option("QTY:1", "1"), Option("QTY:2", "2"), Option("QTY:0", "Remove")])
    [poll] = adapter_for(poll_settings).render("u", msg)
    assert [(o["name"], o["id"]) for o in poll["options"]] == [
        ("1", "QTY:1"), ("2", "QTY:2"), ("Remove", "QTY:0")]


def test_duplicate_and_long_option_names_stay_valid(poll_settings: Settings) -> None:
    msg = OutgoingMessage(text="Pick:", options=[Option("QTY:1", "x" * 150),
                                                 Option("QTY:2", "x" * 150)])
    [poll] = adapter_for(poll_settings).render("u", msg)
    names = [o["name"] for o in poll["options"]]
    assert len(set(names)) == 2 and all(len(n) <= 100 for n in names)


def test_one_option_or_polls_off_stay_numbered(poll_settings: Settings, web_settings) -> None:
    one = OutgoingMessage(text="Phone?", options=[Option("PHONE:use_wa", "Use this number")])
    [body] = adapter_for(poll_settings).render("u", one)
    assert body["type"] == "text" and "1. Use this number" in body["text"]
    two = OutgoingMessage(text="Pick:", options=[Option("A", "A"), Option("B", "B")])
    [body] = adapter_for(web_settings).render("u", two)
    assert body["type"] == "text" and "1. A\n2. B" in body["text"]


def test_more_than_twelve_options_stay_numbered(poll_settings: Settings) -> None:
    many = OutgoingMessage(text="Pick:", options=[Option(f"X:{i}", f"O{i}") for i in range(13)])
    [body] = adapter_for(poll_settings).render("u", many)
    assert body["type"] == "text"


def test_image_then_poll_with_the_text_as_caption(poll_settings: Settings) -> None:
    msg = OutgoingMessage(text="Scan the QR and pay Rs 540.", image_path="/pay/fonepay/qr.png",
                          options=[Option("PAID:fonepay", "I have paid"),
                                   Option("PAY:change", "Other method")])
    image, poll = adapter_for(poll_settings).render("u", msg)
    assert image == {"type": "image", "to": "u", "url": "/pay/fonepay/qr.png",
                     "caption": "Scan the QR and pay Rs 540."}
    assert poll["type"] == "poll" and poll["name"] == "Tap your choice:"


async def test_poll_goes_to_send_poll(poll_settings: Settings) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "id": "P1"})

    res = await adapter_for(poll_settings, handler).send(
        "u", OutgoingMessage(text="Pick one?", options=[Option("A", "A"), Option("B", "B")]))
    assert res.ok and [r.url.path for r in seen] == ["/send-poll"]


async def test_old_bridge_without_polls_falls_back_to_numbers(poll_settings, monkeypatch) -> None:
    monkeypatch.setattr(WhatsAppWebAdapter, "retry_delay", 0.0)
    seen: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content)))
        if request.url.path == "/send-poll":
            return httpx.Response(404, json={"ok": False, "error": "not found"})
        return httpx.Response(200, json={"ok": True})

    res = await adapter_for(poll_settings, handler).send(
        "u", OutgoingMessage(text="Hello\n\nPick one?", options=[Option("A", "A"),
                                                                 Option("B", "B")]))
    assert res.ok
    assert [p for p, _ in seen] == ["/send", "/send-poll", "/send"]
    assert seen[-1][1]["text"].startswith("Pick one?\n\n1. A\n2. B")


def test_parse_poll_vote_uses_the_option_id(web_settings: Settings) -> None:
    [m] = adapter_for(web_settings).parse(inbound(
        message_id="poll.V1", type="poll_vote", text="2", payload="CAT:momo", option="2. Momo"))
    assert m.kind == "payload" and m.payload == "CAT:momo" and m.text == "2. Momo"
    assert m.message_id == "waweb.poll.V1" and m.user_id == "9779800000001"


def test_parse_poll_vote_without_id_is_the_typed_number(web_settings: Settings) -> None:
    [m] = adapter_for(web_settings).parse(inbound(type="poll_vote", text="3", payload=None))
    assert m.kind == "text" and m.text == "3"


@pytest.mark.parametrize("payload", ["bad payload", "x" * 70, "CAT:é"])
def test_parse_poll_vote_rejects_odd_payloads(web_settings: Settings, payload) -> None:
    [m] = adapter_for(web_settings).parse(inbound(type="poll_vote", text="1", payload=payload))
    assert m.kind == "text" and m.text == "1"
    assert adapter_for(web_settings).parse(inbound(type="poll_vote", text="", payload="")) == []
