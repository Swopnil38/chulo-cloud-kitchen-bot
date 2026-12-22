"""Delivery time choices for web checkout: "As soon as possible" or a slot later today.

Slots are every DELIVERY_SLOT_MINUTES (default 30), starting DELIVERY_LEAD_MINUTES (default 45)
from now, while the kitchen is open (OPEN_HOURS) and only for today (Kathmandu time). The value
sent by the form is "HH:MM"; the server rebuilds the list when the order is placed and refuses a
slot that is no longer offered (for example a page left open past that time).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.config import Settings
from app.core import clock

ASAP = "asap"
MAX_SLOTS = 32


@dataclass(frozen=True, slots=True)
class Slot:
    value: str          # "18:30"
    label: str          # "6:30 PM"
    at: datetime        # UTC


def delivery_slots(now: datetime, settings: Settings) -> list[Slot]:
    """Later-today slots inside opening hours (empty when scheduling is off)."""
    step = settings.delivery_slot_minutes
    if step <= 0:
        return []
    tz = settings.timezone
    local_now = clock.to_local(now, tz)
    earliest = local_now + timedelta(minutes=max(settings.delivery_lead_minutes, 0))
    # round up to the next whole step after midnight
    minutes = earliest.hour * 60 + earliest.minute + (1 if earliest.second else 0)
    rounded = -(-minutes // step) * step
    start = earliest.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
        minutes=rounded)
    out: list[Slot] = []
    t = start
    while t.date() == local_now.date() and len(out) < MAX_SLOTS:
        at = t.astimezone(UTC)
        if clock.is_open(at, settings):
            out.append(Slot(value=f"{t:%H:%M}", label=clock.format_time(t.time()), at=at))
        t += timedelta(minutes=step)
    return out


def pick_slot(value: str, now: datetime, settings: Settings) -> tuple[Slot | None, bool]:
    """(slot, ok). "asap" or "" -> (None, True); an offered "HH:MM" -> (slot, True);
    anything else -> (None, False)."""
    value = (value or "").strip().lower()
    if value in ("", ASAP):
        return None, True
    for slot in delivery_slots(now, settings):
        if slot.value == value:
            return slot, True
    return None, False
