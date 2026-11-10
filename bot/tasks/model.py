"""Deadline boundaries for open tasks."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def urgency(due_date: str | None, due_time: str | None, tz: str, now: datetime) -> str:
    """Classify the deadline of an open task."""
    if due_date is None:
        return "none"

    day = date.fromisoformat(due_date)
    zone = ZoneInfo(tz)
    if due_time is not None:
        remaining = datetime.combine(day, time.fromisoformat(due_time), zone) - now
    elif day == date.max:
        # The next midnight is one tick past the last representable local time.
        remaining = datetime.combine(day, time.max, zone) - now + datetime.resolution
    else:
        remaining = datetime.combine(day + timedelta(days=1), time.min, zone) - now

    if remaining <= timedelta():
        return "overdue"
    if remaining >= timedelta(days=7):
        return "none"
    return "soon"
