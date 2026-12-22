"""Golden transcripts: whole WhatsApp orders exactly as the web bridge sends them.

A wording change in data/messages.yaml shows up here as a readable diff. After a deliberate
change, refresh the files:
    UPDATE_GOLDEN=1 python -m pytest tests/core/test_golden_transcripts.py
"""
from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from app.channels.whatsapp_web import TEXT_LIMIT, render_text
from app.container import Container
from app.contracts import OrderStatus, OutgoingMessage, PaymentMethod
from app.core.stubs import LoggingNotifier
from tests.core.conftest import Chat

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "transcripts"


class Transcript:
    """Types like a customer and records both sides as the bridge would show them."""

    def __init__(self, container: Container) -> None:
        self.c = container
        self.chat = Chat(container, user_id="9779800000001")
        self.lines: list[str] = []
        notifier = container.notifier
        assert isinstance(notifier, LoggingNotifier)
        self.notifier = notifier
        self.seen = 0

    def _record(self, who: str, msgs: list[OutgoingMessage]) -> None:
        for m in msgs:
            shown = render_text(m)
            assert len(shown) <= TEXT_LIMIT
            if m.image_path:
                shown = f"[image {m.image_path}]\n{shown}"
            self.lines.append(f"{who}:")
            self.lines += [f"  {row}".rstrip() for row in shown.splitlines()]

    def _notifications(self) -> None:
        for _ch, _uid, msgs in self.notifier.sent[self.seen:]:
            self._record("bot (update)", msgs)
        self.seen = len(self.notifier.sent)

    async def say(self, text: str) -> None:
        self.lines.append(f"customer: {text}")
        self._record("bot", await self.chat.text(text))
        self._notifications()

    async def kitchen(self, label: str, action) -> None:
        self.lines.append(f"-- kitchen: {label}")
        await action
        self._notifications()

    def check(self, name: str) -> None:
        got = "\n".join(self.lines) + "\n"
        path = GOLDEN_DIR / name
        if os.environ.get("UPDATE_GOLDEN") or not path.exists():
            path.write_text(got, encoding="utf-8")
        assert got == path.read_text(encoding="utf-8"), f"{name} changed (UPDATE_GOLDEN=1)"


@pytest.fixture
def bridge_container(core: Callable[..., Container]) -> Container:
    return core(open_hours="10:00-21:30", whatsapp_provider="web_bridge",
                bridge_token="t" * 32, whatsapp_enabled=True,
                notify_statuses_whatsapp="preparing,out_for_delivery,delivered")


async def test_cod_order(bridge_container: Container) -> None:
    tr = Transcript(bridge_container)
    for line in ("namaste", "1", "1", "1", "2", "2", "5", "1", "1", "help", "1",
                 "Sita Sharma", "1", "Baneshwor, near Everest Bank", "1",
                 "less spicy please", "1", "status"):
        await tr.say(line)
    order = bridge_container.orders.latest_for_user(tr.chat.channel, tr.chat.user_id)
    assert order is not None and order.payment_method is PaymentMethod.COD
    for status in (OrderStatus.PREPARING, OrderStatus.READY, OrderStatus.OUT_FOR_DELIVERY,
                   OrderStatus.DELIVERED):
        await tr.kitchen(status.value.replace("_", " "),
                         bridge_container.orders.set_status(order.id, status))
    tr.check("web_bridge_cod.txt")


async def test_esewa_order_returning_customer(bridge_container: Container) -> None:
    tr = Transcript(bridge_container)
    # first order: saves Sita's details
    for line in ("hi", "1", "1", "1", "2", "1", "Sita Sharma", "1",
                 "Baneshwor, near Everest Bank", "1", "1"):
        await tr.chat.text(line)
    tr.notifier.sent.clear()
    tr.seen = 0
    for line in ("hi", "1", "3", "0", "3", "2", "2", "cart", "1", "1", "2", "1"):
        await tr.say(line)
    order = bridge_container.orders.latest_for_user(tr.chat.channel, tr.chat.user_id)
    assert order is not None and order.payment_method is PaymentMethod.ESEWA
    await tr.kitchen("eSewa confirms the payment", bridge_container.orders.mark_paid(
        order.id, method=PaymentMethod.ESEWA, payment_ref="ESEWA-TEST-1"))
    await tr.say("status")
    await tr.say("staff")
    await tr.say("hello?")
    tr.check("web_bridge_esewa.txt")
