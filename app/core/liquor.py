"""Liquor rules shared by the web store and the chat: on/off, selling hours, dry days, age.

Menu categories with `section: liquor` hold the bottles. LIQUOR_ENABLED=false hides them
everywhere. Outside LIQUOR_HOURS (Kathmandu time) and on LIQUOR_DRY_DAYS they stay visible on
the website but cannot be added or ordered, and the chat does not offer them. Every liquor order
needs an 18+ confirmation (LIQUOR_MIN_AGE) and the ticket tells the rider to check ID.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Literal

from app.core import clock

if TYPE_CHECKING:
    from app.config import Settings

Reason = Literal["ok", "disabled", "dry_day", "hours"]
RIDER_NOTE = "LIQUOR - CHECK ID"


@dataclass(frozen=True, slots=True)
class LiquorState:
    reason: Reason
    hours: str            # "11:00 AM - 10:00 PM" or "24 hours"
    min_age: int

    @property
    def enabled(self) -> bool:
        return self.reason != "disabled"

    @property
    def sellable(self) -> bool:
        return self.reason == "ok"

    @property
    def note(self) -> str:
        """One line for customers on why bottles cannot be added right now ("" when they can)."""
        if self.reason == "hours":
            return f"Liquor is sold {self.hours} only."
        if self.reason == "dry_day":
            return "No liquor sales today (dry day)."
        if self.reason == "disabled":
            return "Liquor is not sold at the moment."
        return ""


def dry_days(settings: Settings) -> set[date]:
    out: set[date] = set()
    for part in settings.liquor_dry_days.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.add(date.fromisoformat(part))
        except ValueError:
            continue   # the doctor reports bad dates; a typo must not stop the shop
    return out


def bad_dry_days(settings: Settings) -> list[str]:
    """Entries of LIQUOR_DRY_DAYS that are not YYYY-MM-DD dates (for the doctor)."""
    bad = []
    for part in settings.liquor_dry_days.replace(";", ",").split(","):
        part = part.strip()
        if part:
            try:
                date.fromisoformat(part)
            except ValueError:
                bad.append(part)
    return bad


def _hours_text(settings: Settings) -> str:
    opens, closes = clock.parse_open_hours(settings.liquor_hours)
    if opens == closes:
        return "24 hours"
    return f"{clock.format_time(opens)} - {clock.format_time(closes)}"


def _within_hours(now: datetime, settings: Settings) -> bool:
    opens, closes = clock.parse_open_hours(settings.liquor_hours)
    t = clock.to_local(now, settings.timezone).time().replace(second=0, microsecond=0)
    if opens == closes:
        return True
    if opens < closes:
        return opens <= t < closes
    return t >= opens or t < closes


def liquor_state(now: datetime, settings: Settings) -> LiquorState:
    hours = _hours_text(settings)
    if not settings.liquor_enabled:
        return LiquorState("disabled", hours, settings.liquor_min_age)
    if clock.to_local(now, settings.timezone).date() in dry_days(settings):
        return LiquorState("dry_day", hours, settings.liquor_min_age)
    if not _within_hours(now, settings):
        return LiquorState("hours", hours, settings.liquor_min_age)
    return LiquorState("ok", hours, settings.liquor_min_age)
