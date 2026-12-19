"""Fixtures for core tests: fixed clock, recording sink, chat driver."""
from __future__ import annotations

import itertools
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.container import Container
from app.contracts import (
    Channel,
    ConvState,
    IncomingMessage,
    OrderView,
    OutgoingMessage,
    SinkResult,
)
from app.core.cart import Cart
from app.core.conversation import check_messages
from app.db import repo

# 2026-12-19 06:00 UTC = 11:45 in Kathmandu (open)
T0 = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)


class FixedClock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


class RecordingSink:
    """OrderSink that records calls and returns configurable results."""

    def __init__(self) -> None:
        self.confirmed: list[OrderView] = []
        self.reprinted: list[OrderView] = []
        self.excel_retries: list[OrderView] = []
        self.result = SinkResult(excel_ok=True, printed=True)
        self.reprint_result = SinkResult(excel_ok=True, printed=True)
        self.retry_ok = True
        self.raise_on_confirm = False

    async def on_order_confirmed(self, order: OrderView) -> SinkResult:
        self.confirmed.append(order)
        if self.raise_on_confirm:
            raise RuntimeError("printer on fire")
        return self.result

    async def reprint(self, order: OrderView) -> SinkResult:
        self.reprinted.append(order)
        return self.reprint_result

    async def retry_excel(self, order: OrderView) -> bool:
        self.excel_retries.append(order)
        return self.retry_ok


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture
def sink() -> RecordingSink:
    return RecordingSink()


@pytest.fixture
def core(make_container: Callable[..., Container], clock: FixedClock,
         sink: RecordingSink) -> Callable[..., Container]:
    """core(**overrides) -> container wired to the fixed clock and recording sink."""

    def _make(**overrides: Any) -> Container:
        overrides.setdefault("sink", sink)
        c = make_container(**overrides)
        c.engine.clock = clock
        c.orders.clock = clock
        c.budget.clock = clock
        return c

    return _make


@pytest.fixture
def container(core: Callable[..., Container]) -> Container:
    return core()


class Chat:
    """Drives the engine like a customer and checks every reply against the engine rules."""

    _ids = itertools.count(1)

    def __init__(self, container: Container, channel: Channel = Channel.WHATSAPP,
                 user_id: str = "9779800000001") -> None:
        self.c = container
        self.channel = channel
        self.user_id = user_id
        self.last: list[OutgoingMessage] = []

    def _mid(self) -> str:
        return f"test-{next(self._ids)}"

    async def send(self, msg: IncomingMessage) -> list[OutgoingMessage]:
        self.last = await self.c.engine.handle(msg)
        assert check_messages(self.last) == []
        return self.last

    async def text(self, body: str, *, message_id: str | None = None) -> list[OutgoingMessage]:
        return await self.send(IncomingMessage(
            channel=self.channel, user_id=self.user_id, message_id=message_id or self._mid(),
            kind="text", text=body))

    async def tap(self, payload: str, *, message_id: str | None = None) -> list[OutgoingMessage]:
        return await self.send(IncomingMessage(
            channel=self.channel, user_id=self.user_id, message_id=message_id or self._mid(),
            kind="payload", payload=payload, text=payload))

    async def media(self) -> list[OutgoingMessage]:
        return await self.send(IncomingMessage(
            channel=self.channel, user_id=self.user_id, message_id=self._mid(), kind="media",
            media_id="img-1"))

    def _session(self):
        with self.c.session_factory() as db, db.begin():
            sess = repo.get_or_create_session(db, self.channel, self.user_id)
            return sess.state, sess.cart_json, sess.context_json, sess.last_options_json

    @property
    def state(self) -> ConvState:
        return ConvState(self._session()[0])

    @property
    def cart(self) -> Cart:
        return Cart.from_json(self._session()[1])

    @property
    def ctx(self) -> dict[str, Any]:
        return json.loads(self._session()[2])

    @property
    def text_out(self) -> str:
        return "\n".join(m.text for m in self.last)

    @property
    def option_ids(self) -> list[str]:
        return [o.id for m in self.last for o in m.options]


@pytest.fixture
def chat(container: Container) -> Chat:
    return Chat(container)
