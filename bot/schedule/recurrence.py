from __future__ import annotations

from collections.abc import Iterator
from datetime import date

PERIOD_DAYS = {"once": None, "daily": 1, "weekly": 7, "biweekly": 14}


def occurrence_days(
    first: date,
    period: str,
    until: date | None,
    start: date,
    end: date,
) -> Iterator[date]:
    """Yield original dates in an inclusive window, anchored at the first date."""
    interval = PERIOD_DAYS[period]
    lower = max(first, start)
    upper = min(end, until) if until is not None else end
    if interval is None:
        if lower <= first <= upper:
            yield first
        return

    first_day = first.toordinal()
    lower_day = lower.toordinal()
    aligned = lower_day + (first_day - lower_day) % interval
    for ordinal in range(aligned, upper.toordinal() + 1, interval):
        yield date.fromordinal(ordinal)
