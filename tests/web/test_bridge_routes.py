"""WhatsApp web bridge inbound route: auth, loopback only, hidden from the tunnel, full order."""
from __future__ import annotations

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.channels.base import ChannelAdapter
from app.channels.registry import ChannelRegistry
from app.contracts import Channel, OrderStatus, PaymentMethod, PaymentStatus
from app.db.models import Order, OutboundLog
from app.main import create_app
from app.web.bridge_routes import INBOUND_PATH

TOKEN = "bridge-secret"
LOCAL = ("127.0.0.1", 50123)
# typed-number flows: polls off (the poll flow below turns them on)
WEB = {"whatsapp_enabled": True, "whatsapp_provider": "web_bridge", "bridge_token": TOKEN,
       "whatsapp_web_polls": False}


class FakeBridge:
    """The Node bridge as seen from Python: records /send and /send-image bodies."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["x-bridge-token"] == TOKEN
        self.sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "id": f"OUT{len(self.sent)}"})

    @property
    def last_text(self) -> str:
        return next(b["text"] for p, b in reversed(self.sent) if p == "/send")


@pytest.fixture
def bridge() -> FakeBridge:
    return FakeBridge()


@pytest.fixture
def web_container(make_container, bridge, monkeypatch):
    monkeypatch.setattr(ChannelAdapter, "retry_delay", 0.0)
    http = httpx.AsyncClient(transport=httpx.MockTransport(bridge))
    c = make_container(**WEB, payment_methods="cod,esewa,fonepay", http=http)
    c.notifier = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget)
    c.orders.notifier = c.notifier
    return c


@pytest.fixture
def local_client(web_container):
    with TestClient(create_app(web_container), client=LOCAL) as client:
        yield client


class Customer:
    def __init__(self, client: TestClient, phone: str = "9779800000001") -> None:
        self.client = client
        self.phone = phone
        self.n = 0

    def say(self, text: str) -> httpx.Response:
        self.n += 1
        body = {"message_id": f"3EB0{self.n:04d}", "from": f"{self.phone}@s.whatsapp.net",
                "phone": self.phone, "name": "Sita", "text": text,
                "timestamp": 1766400000 + self.n, "type": "text"}
        r = self.client.post(INBOUND_PATH, json=body, headers={"X-Bridge-Token": TOKEN})
        assert r.status_code == 200, r.text
        return r


def number_for(text: str, label: str) -> str:
    """The number the customer types for the menu row that starts with `label`."""
    m = re.search(rf"^(\d+)\. {re.escape(label)}", text, re.MULTILINE)
    assert m, f"{label!r} not offered in:\n{text}"
    return m.group(1)


# ---------------------------------------------------------------- access control

def test_needs_the_token(local_client, bridge) -> None:
    body = {"message_id": "A", "phone": "9779800000001", "text": "hi"}
    assert local_client.post(INBOUND_PATH, json=body).status_code == 403
    assert local_client.post(INBOUND_PATH, json=body,
                             headers={"X-Bridge-Token": "wrong"}).status_code == 403
    assert bridge.sent == []


def test_unset_token_never_matches(make_container) -> None:
    c = make_container(**{**WEB, "bridge_token": ""})
    with TestClient(create_app(c), client=LOCAL) as client:
        r = client.post(INBOUND_PATH, json={}, headers={"X-Bridge-Token": ""})
    assert r.status_code == 403


def test_only_from_loopback(web_container) -> None:
    with TestClient(create_app(web_container), client=("192.168.1.20", 4000)) as client:
        r = client.post(INBOUND_PATH, json={}, headers={"X-Bridge-Token": TOKEN})
    assert r.status_code == 404


def test_hidden_from_the_tunnel(local_client) -> None:
    r = local_client.post(INBOUND_PATH, json={},
                          headers={"X-Bridge-Token": TOKEN, "CF-Connecting-IP": "1.2.3.4"})
    assert r.status_code == 404


def test_404_when_provider_is_cloud_api(make_container) -> None:
    c = make_container(whatsapp_enabled=True, bridge_token=TOKEN)
    with TestClient(create_app(c), client=LOCAL) as client:
        r = client.post(INBOUND_PATH, json={}, headers={"X-Bridge-Token": TOKEN})
    assert r.status_code == 404


def test_meta_whatsapp_webhook_is_off_in_bridge_mode(local_client) -> None:
    assert local_client.get("/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"}).status_code == 404
    assert local_client.post("/webhooks/whatsapp", json={}).status_code == 404


def test_bad_json_and_large_body(local_client) -> None:
    h = {"X-Bridge-Token": TOKEN}
    assert local_client.post(INBOUND_PATH, content=b"{", headers=h).status_code == 400
    assert local_client.post(INBOUND_PATH, content=b"x" * 300_000, headers=h).status_code == 413


# ---------------------------------------------------------------- behaviour

def test_reply_and_idempotency(local_client, bridge, web_container) -> None:
    body = {"message_id": "DUP1", "phone": "9779800000001", "text": "hi", "type": "text"}
    h = {"X-Bridge-Token": TOKEN}
    assert local_client.post(INBOUND_PATH, json=body, headers=h).json()["accepted"] == 1
    local_client.post(INBOUND_PATH, json=body, headers=h)
    assert len(bridge.sent) == 1
    path, sent = bridge.sent[0]
    assert path == "/send" and sent["to"] == "9779800000001"
    assert "1. View menu" in sent["text"] and "Reply with a number" in sent["text"]
    with web_container.session_factory() as db:
        assert db.scalar(select(OutboundLog.billable)) is False


def test_unsupported_media_gets_a_polite_text(local_client, bridge) -> None:
    body = {"message_id": "IMG1", "phone": "9779800000001", "text": "", "type": "unsupported"}
    local_client.post(INBOUND_PATH, json=body, headers={"X-Bridge-Token": TOKEN})
    assert "only read text" in bridge.last_text


def test_per_customer_rate_limit(make_container, bridge, monkeypatch) -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(bridge))
    c = make_container(**WEB, bridge_max_inbound_per_minute=2, http=http)
    c.notifier = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget)
    with TestClient(create_app(c), client=LOCAL) as client:
        accepted = [Customer(client).say("hi").json()["accepted"] for _ in range(3)]
        other = Customer(client, phone="9779800000002").say("hi").json()["accepted"]
    assert accepted == [1, 1, 0] and other == 1


def test_full_cod_order_with_typed_numbers_only(local_client, bridge, web_container) -> None:
    sita = Customer(local_client)
    sita.say("hi")
    sita.say(number_for(bridge.last_text, "View menu"))
    sita.say(number_for(bridge.last_text, "Momo"))
    sita.say("1")                                    # first momo on the list
    assert "Reply with a number (1, 2 or 3)" in bridge.last_text
    sita.say("2")                                    # quantity, not an option index
    sita.say(number_for(bridge.last_text, "Checkout"))
    sita.say("Sita Sharma")
    sita.say(number_for(bridge.last_text, "Use this number"))
    sita.say("Baneshwor, near Everest Bank")
    sita.say(number_for(bridge.last_text, "Cash on Delivery"))
    sita.say(number_for(bridge.last_text, "Confirm order"))

    with web_container.session_factory() as db:
        [order] = db.scalars(select(Order)).all()
        assert order.channel == Channel.WHATSAPP.value
        assert order.channel_user_id == "9779800000001"
        assert order.phone == "9800000001" and order.customer_name == "Sita Sharma"
        assert order.payment_method == PaymentMethod.COD.value
        assert order.payment_status == PaymentStatus.COD_DUE.value
        assert order.status == OrderStatus.CONFIRMED.value
        assert order.total == 540            # 2 x Rs 220 + Rs 100 delivery
        assert db.scalar(select(OutboundLog).where(OutboundLog.billable.is_(True))) is None
    assert all(p == "/send" for p, _ in bridge.sent)
    assert "Cash on Delivery" in bridge.last_text and "Order confirmed" in bridge.last_text


def test_fonepay_qr_goes_through_send_image(local_client, bridge) -> None:
    sita = Customer(local_client, phone="9779800000007")
    for step in ("hi", "View menu", "Momo"):
        sita.say(step if step == "hi" else number_for(bridge.last_text, step))
    sita.say("1")
    sita.say("2")
    sita.say(number_for(bridge.last_text, "Checkout"))
    sita.say("Ram Thapa")
    sita.say(number_for(bridge.last_text, "Use this number"))
    sita.say("Koteshwor, Kathmandu")
    sita.say(number_for(bridge.last_text, "Fonepay"))
    sita.say(number_for(bridge.last_text, "Confirm order"))
    images = [b for p, b in bridge.sent if p == "/send-image"]
    assert images and images[-1]["url"] == "/pay/fonepay/qr.png"
    assert images[-1]["to"] == "9779800000007"
    sita.say(number_for(bridge.last_text, "I have paid"))
    with local_client.app.state.container.session_factory() as db:
        [order] = db.scalars(select(Order)).all()
        assert order.payment_claimed is True


# ---------------------------------------------------------------- polls

class PollBridge(FakeBridge):
    """Also answers /send-poll and remembers the polls, like the Node bridge's poll store."""

    @property
    def last_poll(self) -> dict:
        return next(b for p, b in reversed(self.sent) if p == "/send-poll")


def tap(client: TestClient, poll: dict, label: str, n: int, phone: str = "9779800000001"):
    """What the bridge forwards when the customer taps the option that contains `label`."""
    index, option = next((i, o) for i, o in enumerate(poll["options"]) if label in o["name"])
    body = {"message_id": f"poll.V{n}", "from": f"{phone}@s.whatsapp.net", "phone": phone,
            "name": None, "text": str(index + 1), "payload": option["id"],
            "option": option["name"], "poll_id": "P", "timestamp": 1766400000 + n,
            "type": "poll_vote"}
    r = client.post(INBOUND_PATH, json=body, headers={"X-Bridge-Token": TOKEN})
    assert r.status_code == 200 and r.json()["accepted"] == 1


def test_full_cod_order_by_tapping_polls(make_container, monkeypatch) -> None:
    monkeypatch.setattr(ChannelAdapter, "retry_delay", 0.0)
    bridge = PollBridge()
    http = httpx.AsyncClient(transport=httpx.MockTransport(bridge))
    c = make_container(**{**WEB, "whatsapp_web_polls": True}, payment_methods="cod,esewa",
                       http=http)
    c.notifier = ChannelRegistry(c.settings, c.http, c.session_factory, c.budget)
    c.orders.notifier = c.notifier
    with TestClient(create_app(c), client=LOCAL) as client:
        sita = Customer(client)
        sita.say("hi")
        assert bridge.sent[-1][0] == "/send-poll"
        tap(client, bridge.last_poll, "View menu", 1)
        tap(client, bridge.last_poll, "Momo", 2)
        assert bridge.last_poll["options"][-1] == {"name": "0. Back", "id": "NAV:back"}
        tap(client, bridge.last_poll, "1. ", 3)                  # first momo on the list
        assert [o["name"] for o in bridge.last_poll["options"]] == ["1", "2", "3"]
        tap(client, bridge.last_poll, "2", 4)                    # quantity 2
        tap(client, bridge.last_poll, "Checkout", 5)
        sita.say("Sita Sharma")
        sita.say("1")                    # typed number still works: "Use this number"
        sita.say("Baneshwor, near Everest Bank")
        tap(client, bridge.last_poll, "Cash on Delivery", 6)
        tap(client, bridge.last_poll, "Confirm order", 7)
        tap(client, bridge.last_poll, "Confirm order", 7)        # same vote again: ignored
    with c.session_factory() as db:
        [order] = db.scalars(select(Order)).all()
        assert order.status == OrderStatus.CONFIRMED.value and order.total == 540
    assert "Order confirmed" in bridge.last_text
    assert all(len(b["options"]) <= 12 for p, b in bridge.sent if p == "/send-poll")
