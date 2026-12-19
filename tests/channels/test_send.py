"""Signature checks, Graph API sending with retries, and the channel registry."""
from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest
import respx
from sqlalchemy import select

from app.channels.base import sign_body, verify_meta_signature
from app.channels.messenger import MessengerAdapter
from app.channels.registry import ChannelRegistry, build_notifier
from app.channels.whatsapp import WhatsAppAdapter
from app.contracts import Channel, IncomingMessage, Option, OutgoingMessage
from app.core.clock import utcnow
from app.db import repo
from app.db.models import OutboundLog
from tests.channels.conftest import META_OVERRIDES

WA_URL = "https://graph.facebook.com/v26.0/100000000000003/messages"
FB_URL = "https://graph.facebook.com/v26.0/me/messages"
WA_USER = "9779800000001"
OK = {"messaging_product": "whatsapp", "messages": [{"id": "wamid.OUT"}]}


# ---------------------------------------------------------------- signature

def test_signature_valid():
    body = b'{"object":"page"}'
    assert verify_meta_signature("s3cret", body, sign_body("s3cret", body))


def test_signature_accepts_upper_case_hex():
    body = b"{}"
    header = sign_body("s3cret", body)
    assert verify_meta_signature("s3cret", body, "sha256=" + header[7:].upper())


@pytest.mark.parametrize("header", [None, "", "sha256=", "sha1=abc", "sha256=deadbeef",
                                    "garbage", "sha256=\u00e9\u00e9"])
def test_signature_invalid_or_missing(header):
    assert not verify_meta_signature("s3cret", b"{}", header)


def test_signature_wrong_secret_or_tampered_body():
    header = sign_body("s3cret", b'{"a":1}')
    assert not verify_meta_signature("other", b'{"a":1}', header)
    assert not verify_meta_signature("s3cret", b'{"a":2}', header)


def test_signature_empty_secret_always_fails():
    assert not verify_meta_signature("", b"{}", sign_body("", b"{}"))


# ---------------------------------------------------------------- adapter send

@respx.mock
async def test_send_posts_with_bearer_token(meta_settings, http):
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json=OK))
    res = await WhatsAppAdapter(meta_settings, http).send(WA_USER, OutgoingMessage(text="hi"))
    assert res.ok and res.api_calls == 1
    assert route.calls[0].request.headers["Authorization"] == "Bearer WA-TOKEN"


@respx.mock
async def test_send_retries_once_on_5xx(meta_settings, http):
    route = respx.post(WA_URL).mock(side_effect=[httpx.Response(503),
                                                 httpx.Response(200, json=OK)])
    res = await WhatsAppAdapter(meta_settings, http).send(WA_USER, OutgoingMessage(text="hi"))
    assert res.ok and route.call_count == 2


@respx.mock
async def test_send_retries_once_on_timeout_then_gives_up(meta_settings, http):
    route = respx.post(WA_URL).mock(side_effect=httpx.ConnectTimeout("slow"))
    res = await WhatsAppAdapter(meta_settings, http).send(WA_USER, OutgoingMessage(text="hi"))
    assert not res.ok and route.call_count == 2
    assert "ConnectTimeout" in res.error


@respx.mock
async def test_send_does_not_retry_4xx_and_reports_meta_error(meta_settings, http):
    err = {"error": {"message": "Re-engagement message", "code": 131047, "type": "OAuthException"}}
    route = respx.post(WA_URL).mock(return_value=httpx.Response(400, json=err))
    res = await WhatsAppAdapter(meta_settings, http).send(WA_USER, OutgoingMessage(text="hi"))
    assert not res.ok and route.call_count == 1
    assert res.status_code == 400 and "131047" in res.error


@respx.mock
async def test_send_stops_after_first_failed_body(meta_settings, http):
    route = respx.post(FB_URL).mock(return_value=httpx.Response(400, json={}))
    msg = OutgoingMessage(text="Scan", image_path="/qr.png")
    results = await MessengerAdapter(meta_settings, http).send_detailed("P1", msg)
    assert len(results) == 1 and route.call_count == 1


@respx.mock
async def test_mark_read(meta_settings, http):
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json={"success": True}))
    adapter = WhatsAppAdapter(meta_settings, http)
    msg = IncomingMessage(channel=Channel.WHATSAPP, user_id=WA_USER, message_id="wamid.ABC",
                          kind="text", text="hi")
    await adapter.mark_read(msg)
    assert json.loads(route.calls[0].request.content) == {
        "messaging_product": "whatsapp", "status": "read", "message_id": "wamid.ABC"}


@respx.mock
async def test_mark_read_disabled_and_never_raises(meta_settings, http):
    route = respx.post(WA_URL).mock(side_effect=httpx.ConnectError("down"))
    msg = IncomingMessage(channel=Channel.WHATSAPP, user_id=WA_USER, message_id="wamid.ABC",
                          kind="text", text="hi")
    await WhatsAppAdapter(meta_settings, http).mark_read(msg)       # swallowed
    off = meta_settings.model_copy(update={"whatsapp_mark_read": False})
    await WhatsAppAdapter(off, http).mark_read(msg)
    assert route.call_count == 1


# ---------------------------------------------------------------- registry

@pytest.fixture
def container(make_container):
    return make_container(**META_OVERRIDES)


@pytest.fixture
def registry(container):
    return ChannelRegistry(container.settings, container.http, container.session_factory,
                           container.budget)


def open_window(container, channel=Channel.WHATSAPP, user=WA_USER, ago=timedelta(minutes=1)):
    with container.session_factory() as db, db.begin():
        repo.touch_inbound(db, channel, user, utcnow() - ago)


def log_rows(container):
    with container.session_factory() as db:
        return db.scalars(select(OutboundLog)).all()


def test_build_notifier_returns_registry(container):
    n = build_notifier(container.settings, container.http, container.session_factory,
                       container.budget)
    assert isinstance(n, ChannelRegistry)
    assert set(n.adapters) == {Channel.MESSENGER, Channel.INSTAGRAM, Channel.WHATSAPP}


@respx.mock
async def test_registry_sends_and_records_billable(container, registry):
    open_window(container)
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json=OK))
    msg = OutgoingMessage(text="Scan", image_path="/qr.png",
                          options=[Option("PAID:fonepay", "I have paid")])
    assert await registry.send(Channel.WHATSAPP, WA_USER, [msg])
    assert route.call_count == 2
    rows = log_rows(container)
    assert [r.kind for r in rows] == ["image", "buttons"]
    assert all(r.billable and r.ok for r in rows)
    assert container.budget.used_this_month(Channel.WHATSAPP) == 2


@respx.mock
async def test_registry_records_failures_not_billable(container, registry):
    open_window(container)
    respx.post(WA_URL).mock(return_value=httpx.Response(400, json={"error": {"code": 10}}))
    assert not await registry.send(Channel.WHATSAPP, WA_USER, [OutgoingMessage(text="x")])
    [row] = log_rows(container)
    assert not row.ok and not row.billable and "code 10" in row.error


@respx.mock
async def test_registry_refuses_outside_24h_window(container, registry):
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json=OK))
    assert not await registry.send(Channel.WHATSAPP, WA_USER, [OutgoingMessage(text="x")])
    open_window(container, ago=timedelta(hours=25))
    assert not await registry.send(Channel.WHATSAPP, WA_USER, [OutgoingMessage(text="x")])
    assert route.call_count == 0


@respx.mock
async def test_registry_lean_mode_drops_optional(container, make_container):
    c = make_container(**META_OVERRIDES, whatsapp_monthly_free=0)
    reg = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget)
    open_window(c)
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json=OK))
    msgs = [OutgoingMessage(text="Your order is ready", optional=True),
            OutgoingMessage(text="Required")]
    assert await reg.send(Channel.WHATSAPP, WA_USER, msgs)
    assert route.call_count == 1
    assert await reg.send(Channel.WHATSAPP, WA_USER, [msgs[0]])   # nothing left: ok, no call
    assert route.call_count == 1


@respx.mock
async def test_registry_lean_mode_only_for_whatsapp(make_container):
    c = make_container(**META_OVERRIDES, whatsapp_monthly_free=0)
    reg = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget)
    open_window(c, Channel.MESSENGER, "P1")
    route = respx.post(FB_URL).mock(return_value=httpx.Response(200, json={}))
    assert await reg.send(Channel.MESSENGER, "P1", [OutgoingMessage(text="ready",
                                                                    optional=True)])
    assert route.call_count == 1
    [row] = log_rows(c)
    assert row.ok and not row.billable


@respx.mock
async def test_registry_hard_stop(make_container):
    c = make_container(**META_OVERRIDES, whatsapp_monthly_free=0, whatsapp_hard_stop=True)
    reg = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget)
    open_window(c)
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json=OK))
    assert not await reg.send(Channel.WHATSAPP, WA_USER, [OutgoingMessage(text="x")])
    assert route.call_count == 0


async def test_registry_cli_is_noop_and_disabled_refused(make_container):
    c = make_container()   # all Meta channels disabled
    reg = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget)
    assert await reg.send(Channel.CLI, "u", [OutgoingMessage(text="x")])
    assert not await reg.send(Channel.WHATSAPP, WA_USER, [OutgoingMessage(text="x")])
    assert reg.adapter(Channel.CLI) is None


@respx.mock
async def test_registry_stops_after_failed_message(container, registry):
    open_window(container)
    route = respx.post(WA_URL).mock(return_value=httpx.Response(400, json={}))
    ok = await registry.send(Channel.WHATSAPP, WA_USER,
                             [OutgoingMessage(text="a"), OutgoingMessage(text="b")])
    assert not ok and route.call_count == 1
