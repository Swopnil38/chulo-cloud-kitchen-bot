"""Kathmandu time helpers and opening hours."""
from __future__ import annotations

from datetime import UTC, date, datetime, time

import pytest

from app.config import Settings
from app.core.clock import (
    is_open,
    local_day_bounds_utc,
    local_today,
    opening_text,
    parse_open_hours,
    to_local,
    utcnow,
)

TZ = "Asia/Kathmandu"


def test_utcnow_is_aware() -> None:
    assert utcnow().tzinfo is not None


def test_to_local_offset_is_545() -> None:
    local = to_local(datetime(2026, 12, 19, 0, 0, tzinfo=UTC), TZ)
    assert (local.hour, local.minute) == (5, 45)
    naive = to_local(datetime(2026, 12, 19, 0, 0), TZ)
    assert naive == local


def test_local_today_type() -> None:
    assert isinstance(local_today(TZ), date)


def test_day_bounds() -> None:
    start, end = local_day_bounds_utc(date(2026, 12, 19), TZ)
    assert start == datetime(2026, 12, 18, 18, 15, tzinfo=UTC)
    assert end == datetime(2026, 12, 19, 18, 15, tzinfo=UTC)


def test_parse_open_hours() -> None:
    assert parse_open_hours("10:00-21:30") == (time(10, 0), time(21, 30))
    for bad in ("10-21", "10:00", "aa:bb-cc:dd"):
        with pytest.raises(ValueError):
            parse_open_hours(bad)


def _utc_for_local(h: int, m: int) -> datetime:
    # local = UTC + 5:45
    total = (h * 60 + m - 345) % (24 * 60)
    return datetime(2026, 12, 19, total // 60, total % 60, tzinfo=UTC)


@pytest.mark.parametrize("spec, local_hm, expected", [
    ("10:00-21:30", (9, 59), False),
    ("10:00-21:30", (10, 0), True),
    ("10:00-21:30", (21, 29), True),
    ("10:00-21:30", (21, 30), False),
    ("18:00-02:00", (23, 0), True),
    ("18:00-02:00", (1, 30), True),
    ("18:00-02:00", (12, 0), False),
    ("00:00-00:00", (3, 0), True),
])
def test_is_open(spec: str, local_hm: tuple[int, int], expected: bool) -> None:
    settings = Settings(_env_file=None, open_hours=spec)
    assert is_open(_utc_for_local(*local_hm), settings) is expected


def test_opening_text() -> None:
    assert opening_text(Settings(_env_file=None, open_hours="10:00-21:30")) == \
        "10:00 AM - 9:30 PM"
    assert opening_text(Settings(_env_file=None, open_hours="00:00-12:00")) == \
        "12:00 AM - 12:00 PM"
    assert opening_text(Settings(_env_file=None, open_hours="00:00-00:00")) == "24 hours"
