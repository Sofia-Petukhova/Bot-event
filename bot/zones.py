"""Local calendar values and instants in the owner's display zone."""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def at(day: str, clock: str, zone: str) -> datetime:
    return datetime.combine(
        date.fromisoformat(day), time.fromisoformat(clock), ZoneInfo(zone)
    )


def parts(moment: datetime) -> tuple[str, str]:
    return moment.date().isoformat(), moment.time().isoformat(
        timespec="minutes"
    )


def convert(day, clock, source, target):
    if not clock or not source or not target or source == target:
        return day, clock
    try:
        return parts(at(day, clock, source).astimezone(ZoneInfo(target)))
    except OverflowError as error:
        raise ValueError(
            "Не могу показать эту дату в новом часовом поясе. "
            "Выберите другую дату."
        ) from error


def series_moment(day, clock, zone, path):
    """Apply clock corrections for this date, including DST."""
    wall = datetime.combine(date.fromisoformat(day), time.fromisoformat(clock))
    for source, display in json.loads(path):
        wall = wall.replace(tzinfo=ZoneInfo(source)).astimezone(
            ZoneInfo(display)
        )
    return wall.replace(tzinfo=ZoneInfo(zone), fold=0)


def corrected_path(path, source, display):
    # Keep original dates as keys for exceptions and deliveries.
    steps = json.loads(path)
    if source and source != display:
        steps.append((source, display))
    return json.dumps(steps)


def window(start, end, steps=0):
    # Two days cover UTC-12 to UTC+14 in either direction.
    pad = timedelta(days=2 * (1 + steps))
    return (
        start - min(pad, start - date.min),
        end + min(pad, date.max - end),
    )
