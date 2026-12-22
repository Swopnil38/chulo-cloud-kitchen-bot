"""Delivery slots for web checkout: later today, inside opening hours, after the lead time."""
from __future__ import annotations

from datetime import UTC, datetime

from app.core.slots import delivery_slots, pick_slot


def at(hh: int, mm: int) -> datetime:
    """Kathmandu wall time on 2026-12-22 as UTC (UTC+5:45)."""
    total = hh * 60 + mm - 345
    return datetime(2026, 12, 22, total // 60, total % 60, tzinfo=UTC)


def test_slots_start_after_lead_and_stop_at_closing(settings) -> None:
    s = settings.model_copy(update={"open_hours": "10:00-21:30"})
    slots = delivery_slots(at(18, 10), s)
    assert slots[0].value == "19:00"                 # 18:10 + 45 min = 18:55 -> 19:00
    assert slots[-1].value == "21:00"                # 21:30 is closing time
    assert [sl.value for sl in slots] == ["19:00", "19:30", "20:00", "20:30", "21:00"]
    assert slots[0].label == "7:00 PM"
    assert slots[0].at == at(19, 0)


def test_no_slots_after_closing_or_when_off(settings) -> None:
    s = settings.model_copy(update={"open_hours": "10:00-21:30"})
    assert delivery_slots(at(21, 0), s) == []
    off = s.model_copy(update={"delivery_slot_minutes": 0})
    assert delivery_slots(at(12, 0), off) == []


def test_slots_never_go_past_midnight(settings) -> None:
    s = settings.model_copy(update={"open_hours": "00:00-00:00"})
    slots = delivery_slots(at(22, 0), s)
    assert [sl.value for sl in slots] == ["23:00", "23:30"]


def test_pick_slot(settings) -> None:
    s = settings.model_copy(update={"open_hours": "10:00-21:30"})
    now = at(18, 10)
    assert pick_slot("asap", now, s) == (None, True)
    assert pick_slot("", now, s) == (None, True)
    slot, ok = pick_slot("19:30", now, s)
    assert ok and slot is not None and slot.value == "19:30"
    assert pick_slot("18:30", now, s) == (None, False)   # too soon
    assert pick_slot("23:00", now, s) == (None, False)   # closed
    assert pick_slot("nonsense", now, s) == (None, False)
