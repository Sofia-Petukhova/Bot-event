from __future__ import annotations

from datetime import date, datetime, time

from .recurrence import PERIOD_DAYS

DESCRIPTION_FIELDS = (
    "title",
    "room",
    "teacher",
    "lesson_type",
    "place",
    "note",
)
_CLOCK_DATE = date(2000, 1, 1)


def local_time(value: str) -> time:
    parsed = time.fromisoformat(value)
    if parsed.tzinfo is not None:
        raise ValueError("Напишите только местное время, например 09:30.")
    return parsed


def format_time(value: time) -> str:
    if value.second == 0 and value.microsecond == 0:
        return value.isoformat(timespec="minutes")
    return value.isoformat()


def validate_title(title: str) -> None:
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Укажите название.")


def period_allowed(kind: str, period: str) -> bool:
    return period in PERIOD_DAYS and (kind == "event" or period != "daily")


def validate_entry(
    kind: str,
    title: str,
    period: str,
    first: date,
    until: date | None,
    start: time,
    end: time | None,
) -> None:
    validate_title(title)
    if kind not in ("class", "event"):
        raise ValueError("Выберите, что добавить: пару или мероприятие.")
    if not period_allowed(kind, period):
        raise ValueError("Выберите другой вариант повтора.")
    if until is not None and until < first:
        raise ValueError(
            f"Повторы начинаются {first}. "
            "Выберите этот день или более позднюю дату."
        )
    if kind == "class" and end is None:
        raise ValueError("Укажите время окончания пары.")
    if end is not None and end == start:
        raise ValueError(
            "Начало и конец пары совпадают. Выберите другое время."
        )


def shifted_end(start: str, end: str | None, new_start: str) -> str | None:
    if end is None:
        return None
    # Time of day wraps automatically for overnight lessons.
    duration = datetime.combine(
        _CLOCK_DATE, local_time(end)
    ) - datetime.combine(_CLOCK_DATE, local_time(start))
    moved_end = datetime.combine(_CLOCK_DATE, local_time(new_start)) + duration
    return format_time(moved_end.time())
