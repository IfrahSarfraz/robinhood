"""Small shared helpers."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone, date


def utcnow() -> datetime:
    """Naive UTC 'now' (all DB datetimes are naive UTC)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt: datetime | None) -> str | None:
    """ISO-8601 with trailing Z for naive-UTC datetimes."""
    return None if dt is None else dt.isoformat(timespec="seconds") + "Z"


def local_now(offset_hours: float, now: datetime | None = None) -> datetime:
    """Naive local time for a fixed UTC offset (Pakistan: +5)."""
    return (now or utcnow()) + timedelta(hours=offset_hours)


def today_local(offset_hours: float = 5.0) -> date:
    return local_now(offset_hours).date()
