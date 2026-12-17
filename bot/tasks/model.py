"""Task validation and deadline rules."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo


def task_values(
    title: str, due_date: str | None, due_time: str | None
) -> tuple[str, str | None, str | None]:
    """Validate a task and normalize its date for calendar lookups."""
    title = title.strip()
    if not title:
        raise ValueError("Введите название дела.")
    if due_date is not None:
        if len(due_date) == 8 and due_date.isdecimal():
            # Python 3.9 and 3.10 need separators in ISO dates.
            due_date = f"{due_date[:4]}-{due_date[4:6]}-{due_date[6:]}"
        due_date = date.fromisoformat(due_date).isoformat()
    if due_time is not None and (
        due_date is None or time.fromisoformat(due_time).tzinfo is not None
    ):
        raise ValueError(
            "Выберите дату и укажите местное время, например 09:30."
        )
    return title, due_date, due_time


def time_until_deadline(
    due_date: str, due_time: str | None, zone: tzinfo, now: datetime
) -> timedelta:
    """Measure elapsed time in UTC, including across offset changes."""
    day = date.fromisoformat(due_date)
    now = now.astimezone(timezone.utc)
    if due_time is not None:
        deadline = datetime.combine(day, time.fromisoformat(due_time), zone)
        return deadline - now
    if day == date.max:
        # The following midnight cannot be represented directly.
        last = datetime.combine(day, time.max, zone)
        return last - now + datetime.resolution
    return datetime.combine(day + timedelta(days=1), time.min, zone) - now


def urgency(
    due_date: str | None, due_time: str | None, tz: str, now: datetime
) -> str:
    """Classify the deadline of an open task."""
    if due_date is None:
        return "none"

    remaining = time_until_deadline(due_date, due_time, ZoneInfo(tz), now)
    if remaining <= timedelta():
        return "overdue"
    if remaining < timedelta(days=1):
        return "urgent"
    if remaining <= timedelta(days=7):
        return "soon"
    return "later"
