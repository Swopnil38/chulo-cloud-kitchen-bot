"""Webhook routes: handshake, signature, limits, background processing and idempotency."""
from __future__ import annotations

import json

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.channels.base import sign_body
from app.channels.registry import ChannelRegistry
from app.contracts import Channel
from app.db.models import OutboundLog, ProcessedMessage
from app.main import create_app
from app.web import webhooks
from scripts.simulate_webhook import build_payload
from scripts.simulate_webhook import main as simulate_main
from tests.channels.conftest import APP_SECRET, FIXTURES, META_OVERRIDES

WA_URL = "https://graph.facebook.com/v26.0/100000000000003/messages"
FB_URL = "https://graph.facebook.com/v26.0/me/messages"
IG_URL = "https://graph.instagram.com/v26.0/me/messages"
OK = {"messages": [{"id": "wamid.OUT"}]}


@pytest.fixture
def load_fixture():
    def _load(name):
        return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return _load


@pytest.fixture
def meta_container(make_container, monkeypatch):
    from app.channels.base import ChannelAdapter
    monkeypatch.setattr(ChannelAdapter, "retry_delay", 0.0)
    c = make_container(**META_OVERRIDES, whatsapp_mark_read=False)
    c.notifier = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget)
    c.orders.notifier = c.notifier
    return c


@pytest.fixture
def meta_client(meta_container):
    with TestClient(create_app(meta_container)) as client:
        yield client


def post_signed(client, channel, payload, secret=APP_SECRET, raw=None):
    body = raw if raw is not None else json.dumps(payload).encode()
    return client.post(f"/webhooks/{channel}", content=body,
                       headers={"X-Hub-Signature-256": sign_body(secret, body),
                                "Content-Type": "application/json"})


def sends(route):
    return [json.loads(c.request.content) for c in route.calls]


# ---------------------------------------------------------------- handshake

@pytest.mark.parametrize("channel", ["messenger", "instagram", "whatsapp"])
def test_handshake_ok(meta_client, channel):
    r = meta_client.get(f"/webhooks/{channel}", params={
        "hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "1158201444"})
    assert r.status_code == 200 and r.text == "1158201444"


@pytest.mark.parametrize("params", [
    {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"},
    {"hub.mode": "unsubscribe", "hub.verify_token": "verify-me", "hub.challenge": "1"},
    {"hub.mode": "subscribe", "hub.verify_token": "\u00e9", "hub.challenge": "1"},
    {},
])
def test_handshake_refused(meta_client, params):
    assert meta_client.get("/webhooks/whatsapp", params=params).status_code == 403


def test_handshake_refused_when_token_unset(make_container):
    c = make_container(**{**META_OVERRIDES, "meta_verify_token": ""})
    with TestClient(create_app(c)) as client:
        r = client.get("/webhooks/whatsapp", params={
            "hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"})
    assert r.status_code == 403


def test_disabled_or_unknown_channel_404(client):
    # default test container: every Meta channel disabled
    assert client.get("/webhooks/whatsapp").status_code == 404
    assert client.post("/webhooks/messenger", content=b"{}").status_code == 404
    assert client.get("/webhooks/telegram").status_code == 404
    assert client.get("/webhooks/cli").status_code == 404


# ---------------------------------------------------------------- POST checks

def test_post_missing_or_bad_signature_403(meta_client):
    body = json.dumps(build_payload("whatsapp", "9779800000001", text="hi")).encode()
    assert meta_client.post("/webhooks/whatsapp", content=body).status_code == 403
    r = meta_client.post("/webhooks/whatsapp", content=body,
                         headers={"X-Hub-Signature-256": sign_body("not-the-secret", body)})
    assert r.status_code == 403


def test_post_too_large_413(meta_client):
    raw = b"{" + b" " * 1_000_001 + b"}"
    assert post_signed(meta_client, "whatsapp", None, raw=raw).status_code == 413


def test_post_not_json_400(meta_client):
    assert post_signed(meta_client, "whatsapp", None, raw=b"not json").status_code == 400


@respx.mock
def test_post_statuses_acked_and_ignored(meta_client, load_fixture):
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json=OK))
    r = post_signed(meta_client, "whatsapp", load_fixture("whatsapp_statuses"))
    assert r.status_code == 200 and r.text == "EVENT_RECEIVED"
    assert route.call_count == 0


# ---------------------------------------------------------------- processing

@respx.mock
def test_whatsapp_text_gets_one_reply(meta_client, meta_container):
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json=OK))
    r = post_signed(meta_client, "whatsapp", build_payload("whatsapp", "9779800000001",
                                                           text="hi"))
    assert r.status_code == 200
    [body] = sends(route)
    assert body["to"] == "9779800000001" and body["messaging_product"] == "whatsapp"
    with meta_container.session_factory() as db:
        assert db.scalar(select(OutboundLog.billable)) is True


@respx.mock
def test_duplicate_delivery_processed_once(meta_client, meta_container):
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json=OK))
    payload = build_payload("whatsapp", "9779800000001", payload="MENU")
    assert post_signed(meta_client, "whatsapp", payload).status_code == 200
    assert post_signed(meta_client, "whatsapp", payload).status_code == 200
    assert route.call_count == 1
    with meta_container.session_factory() as db:
        assert len(db.scalars(select(ProcessedMessage)).all()) == 1


@respx.mock
def test_messenger_button_tap_reply(meta_client, load_fixture):
    route = respx.post(FB_URL).mock(return_value=httpx.Response(200, json={}))
    assert post_signed(meta_client, "messenger",
                       load_fixture("messenger_quick_reply")).status_code == 200
    [body] = sends(route)
    assert body["recipient"] == {"id": "7000000000000001"}
    assert body["message"]["quick_replies"]
    assert route.calls[0].request.headers["Authorization"] == "Bearer PAGE-TOKEN"


@respx.mock
def test_instagram_uses_instagram_host(meta_client, load_fixture):
    route = respx.post(IG_URL).mock(return_value=httpx.Response(200, json={}))
    assert post_signed(meta_client, "instagram", load_fixture("instagram_text")).status_code == 200
    assert route.call_count == 1


@respx.mock
def test_instagram_app_secret_override(make_container, load_fixture):
    c = make_container(**META_OVERRIDES, instagram_app_secret="ig-only-secret")
    respx.post(IG_URL).mock(return_value=httpx.Response(200, json={}))
    with TestClient(create_app(c)) as client:
        payload = load_fixture("instagram_text")
        assert post_signed(client, "instagram", payload).status_code == 403
        assert post_signed(client, "instagram", payload,
                           secret="ig-only-secret").status_code == 200


@respx.mock
def test_mark_read_sent_before_reply(make_container):
    c = make_container(**META_OVERRIDES)
    c.notifier = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget)
    route = respx.post(WA_URL).mock(return_value=httpx.Response(200, json=OK))
    with TestClient(create_app(c)) as client:
        post_signed(client, "whatsapp", build_payload("whatsapp", "9779800000001", text="hi"))
    bodies = sends(route)
    assert bodies[0]["status"] == "read" and bodies[0]["message_id"].startswith("wamid.")
    assert bodies[1]["type"] == "interactive"
    with c.session_factory() as db:   # read receipts are not counted
        assert len(db.scalars(select(OutboundLog)).all()) == 1


async def test_process_message_never_raises(meta_container, monkeypatch):
    async def boom(msg):
        raise RuntimeError("engine down")
    monkeypatch.setattr(meta_container.engine, "handle", boom)
    adapter = meta_container.notifier.adapter(Channel.WHATSAPP)
    [msg] = adapter.parse(build_payload("whatsapp", "9779800000001", text="hi"))
    await webhooks.process_message(meta_container, msg)   # logged, not raised


def test_stub_notifier_still_parses(make_container):
    c = make_container(**META_OVERRIDES, whatsapp_mark_read=False)   # LoggingNotifier
    with TestClient(create_app(c)) as client:
        r = post_signed(client, "whatsapp", build_payload("whatsapp", "9779800000001",
                                                          text="hi"))
    assert r.status_code == 200
    assert c.notifier.sent and c.notifier.sent[0][1] == "9779800000001"


# ---------------------------------------------------------------- simulator

@pytest.mark.parametrize("channel", ["whatsapp", "messenger", "instagram"])
def test_simulator_payloads_parse(meta_container, channel):
    adapters = webhooks.adapters_for(meta_container)
    adapter = adapters[Channel(channel)]
    [text] = adapter.parse(build_payload(channel, "1001", text="2 momo"))
    [tap] = adapter.parse(build_payload(channel, "1001", payload="CAT:momo"))
    [img] = adapter.parse(build_payload(channel, "1001", image=True))
    assert (text.kind, tap.kind, tap.payload, img.kind) == ("text", "payload", "CAT:momo",
                                                             "media")


def test_simulator_print_mode(capsys):
    assert simulate_main(["--channel", "whatsapp", "--text", "hi", "--secret", "s",
                          "--print"]) == 0
    out = capsys.readouterr().out
    assert "X-Hub-Signature-256: sha256=" in out and "/webhooks/whatsapp" in out
