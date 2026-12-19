"""WhatsApp message budget: counts billable sends per UTC month (phase 0 skeleton)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import Channel
from app.core.clock import utcnow


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    channel: Channel
    used: int
    free_quota: int | None
    warn: bool
    lean: bool


class MessageBudget:
    def __init__(self, session_factory: sessionmaker, settings: Settings,
                 clock: Callable[[], datetime] = utcnow) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.clock = clock

    def record(self, channel: Channel, user_id: str, kind: str, ok: bool,
               error: str | None = None, api_calls: int = 1) -> None:
        raise NotImplementedError

    def used_this_month(self, channel: Channel) -> int:
        raise NotImplementedError

    def lean_mode(self, channel: Channel) -> bool:
        return False

    def status(self) -> list[BudgetStatus]:
        raise NotImplementedError
