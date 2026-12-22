"""WhatsApp message budget: counts billable sends per UTC calendar month."""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import Channel
from app.core.clock import utcnow
from app.db.models import OutboundLog

CACHE_SECONDS = 30.0
STATUS_CHANNELS = (Channel.WHATSAPP, Channel.MESSENGER, Channel.INSTAGRAM)


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    channel: Channel
    used: int
    free_quota: int | None     # None = unlimited/free channel
    warn: bool
    lean: bool


class MessageBudget:
    def __init__(self, session_factory: sessionmaker, settings: Settings,
                 clock: Callable[[], datetime] = utcnow) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.clock = clock
        self._cache: dict[tuple[str, bool], tuple[float, str, int]] = {}

    def _month_start(self) -> datetime:
        now = self.clock()
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    def record(self, channel: Channel, user_id: str, kind: str, ok: bool,
               error: str | None = None, api_calls: int = 1) -> None:
        """One OutboundLog row per API call; billable = WhatsApp Cloud API and ok."""
        now = self.clock()
        billable = channel == Channel.WHATSAPP and ok and self.settings.whatsapp_metered
        with self.session_factory() as db, db.begin():
            for _ in range(max(api_calls, 1)):
                db.add(OutboundLog(channel=str(channel), channel_user_id=user_id,
                                   kind=kind[:16], billable=billable, ok=ok,
                                   error=error, created_at=now))
        self._cache = {k: v for k, v in self._cache.items() if k[0] != str(channel)}

    def _count(self, channel: Channel, billable_only: bool) -> int:
        key = (str(channel), billable_only)
        month = self._month_start().isoformat()
        hit = self._cache.get(key)
        if hit and hit[1] == month and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[2]
        stmt = select(func.count(OutboundLog.id)).where(
            OutboundLog.channel == str(channel),
            OutboundLog.ok.is_(True),
            OutboundLog.created_at >= self._month_start(),
        )
        if billable_only:
            stmt = stmt.where(OutboundLog.billable.is_(True))
        with self.session_factory() as db:
            value = int(db.scalar(stmt) or 0)
        self._cache[key] = (time.monotonic(), month, value)
        return value

    def used_this_month(self, channel: Channel) -> int:
        """Billable, successful sends this UTC month (cached 30 s)."""
        return self._count(channel, billable_only=True)

    def lean_mode(self, channel: Channel) -> bool:
        if channel != Channel.WHATSAPP or not self.settings.whatsapp_metered:
            return False
        return self.used_this_month(channel) >= self.settings.whatsapp_monthly_free

    def status(self) -> list[BudgetStatus]:
        out: list[BudgetStatus] = []
        for ch in STATUS_CHANNELS:
            if ch == Channel.WHATSAPP and self.settings.whatsapp_metered:
                used = self.used_this_month(ch)
                out.append(BudgetStatus(
                    channel=ch, used=used, free_quota=self.settings.whatsapp_monthly_free,
                    warn=used >= self.settings.whatsapp_budget_warn_at,
                    lean=used >= self.settings.whatsapp_monthly_free,
                ))
            else:
                out.append(BudgetStatus(channel=ch, used=self._count(ch, billable_only=False),
                                        free_quota=None, warn=False, lean=False))
        return out
