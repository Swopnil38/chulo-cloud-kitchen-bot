"""Order sink factory (phase 0 stub; replaced by the payments-kitchen workstream)."""
from __future__ import annotations

from app.config import Settings
from app.contracts import OrderSink
from app.core.stubs import NullSink


def build_order_sink(settings: Settings) -> OrderSink:
    return NullSink()
