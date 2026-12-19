"""Render an OutgoingMessage as plain text (CLI, logs, channel fallbacks)."""
from __future__ import annotations

from app.contracts import OutgoingMessage


def render_plain(msg: OutgoingMessage, *, numbered: bool = True) -> str:
    raise NotImplementedError
