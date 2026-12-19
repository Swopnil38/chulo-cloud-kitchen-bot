"""Time helpers (UTC storage, Kathmandu display) and opening hours."""
from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.config import Settings


def utcnow() -> datetime:
    return datetime.now(UTC)


def to_local(dt: datetime, tz: str) -> datetime:
    raise NotImplementedError


def local_today(tz: str) -> date:
    raise NotImplementedError


def parse_open_hours(spec: str) -> tuple[time, time]:
    raise NotImplementedError


def is_open(now: datetime, settings: Settings) -> bool:
    raise NotImplementedError


def opening_text(settings: Settings) -> str:
    raise NotImplementedError
