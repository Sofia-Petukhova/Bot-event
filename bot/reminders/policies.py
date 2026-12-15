"""Notification timing strategies for exact and date-only deadlines."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from datetime import time as local_time
from zoneinfo import ZoneInfo


def _utc_notice(
    local: datetime, lead: timedelta = timedelta()
) -> datetime | None:
    # Apply both adjustments at once. Only the reminder needs to fit
    # into the range of representable UTC times.
    adjustment = local.utcoffset() + lead
    try:
        utc = local.replace(tzinfo=None) - adjustment
    except OverflowError:
        return None
    return utc.replace(tzinfo=timezone.utc)


def _exact_times(
    day: date, clock: local_time, zone: ZoneInfo
) -> list[datetime | None]:
    deadline = datetime.combine(day, clock, zone)
    return [_utc_notice(deadline, timedelta(hours=hours)) for hours in (24, 1)]


def _date_only_times(day: date, zone: ZoneInfo) -> list[datetime | None]:
    days = (day,) if day == date.min else (day - timedelta(days=1), day)
    return [
        _utc_notice(datetime.combine(notice_day, local_time(9), zone))
        for notice_day in days
    ]


def notice_times(
    day: str | None, time: str | None, tz: str, now: datetime
) -> list[datetime]:
    """Return future UTC notification times in chronological order."""
    if day is None:
        return []

    deadline_day = date.fromisoformat(day)
    zone = ZoneInfo(tz)
    if time is None:
        moments = _date_only_times(deadline_day, zone)
    else:
        moments = _exact_times(
            deadline_day, local_time.fromisoformat(time), zone
        )
    return [
        moment for moment in moments if moment is not None and moment > now
    ]
