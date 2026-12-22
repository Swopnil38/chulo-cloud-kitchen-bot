"""Time helpers (UTC storage, Kathmandu display) and opening hours."""
from __future__ import annotations

from datetime import UTC, date, datetime, time
from functools import lru_cache
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from app.config import Settings


@lru_cache(maxsize=8)
def _zone(tz: str) -> ZoneInfo:
    return ZoneInfo(tz)


def utcnow() -> datetime:
    return datetime.now(UTC)


def to_local(dt: datetime, tz: str) -> datetime:
    """Convert to local time; naive datetimes are treated as UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(_zone(tz))


def local_today(tz: str) -> date:
    return datetime.now(_zone(tz)).date()


def local_day_bounds_utc(day: date, tz: str) -> tuple[datetime, datetime]:
    """[start, end) of a local calendar day, as UTC datetimes."""
    zone = _zone(tz)
    start = datetime.combine(day, time(0, 0), tzinfo=zone)
    end = datetime.fromordinal(day.toordinal() + 1).replace(tzinfo=zone)
    return start.astimezone(UTC), end.astimezone(UTC)


def _parse_hhmm(value: str) -> time:
    hh, _, mm = value.strip().partition(":")
    if not hh.isdigit() or not mm.isdigit():
        raise ValueError(f"bad time {value!r}, expected HH:MM")
    return time(int(hh), int(mm))


def parse_open_hours(spec: str) -> tuple[time, time]:
    """'10:00-21:30' -> (10:00, 21:30). Equal times mean open all day."""
    start, sep, end = spec.partition("-")
    if not sep:
        raise ValueError(f"bad OPEN_HOURS {spec!r}, expected HH:MM-HH:MM")
    return _parse_hhmm(start), _parse_hhmm(end)


def is_open(now: datetime, settings: Settings) -> bool:
    opens, closes = parse_open_hours(settings.open_hours)
    t = to_local(now, settings.timezone).time().replace(second=0, microsecond=0)
    if opens == closes:
        return True
    if opens < closes:
        return opens <= t < closes
    return t >= opens or t < closes  # spans midnight


def format_time(t: time) -> str:
    """10:00 -> '10:00 AM'."""
    hour = t.hour % 12 or 12
    return f"{hour}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def opening_text(settings: Settings) -> str:
    opens, closes = parse_open_hours(settings.open_hours)
    if opens == closes:
        return "24 hours"
    return f"{format_time(opens)} - {format_time(closes)}"
