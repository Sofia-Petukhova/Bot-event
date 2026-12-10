"""SQLite storage for series and their exceptions."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from bot.schedule import (
    DESCRIPTION_FIELDS,
    format_time,
    local_time,
    occurrence_days,
    shifted_end,
    validate_entry,
    validate_title,
)

_EDITABLE_FIELDS = (*DESCRIPTION_FIELDS, "end")
_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS schedule_entries (
        id INTEGER PRIMARY KEY,
        owner INTEGER NOT NULL,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        first_day TEXT NOT NULL,
        start TEXT NOT NULL,
        period TEXT NOT NULL,
        until_day TEXT,
        stop_before TEXT,
        end TEXT,
        room TEXT,
        teacher TEXT,
        lesson_type TEXT,
        place TEXT,
        note TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS schedule_exceptions (
        entry_id INTEGER NOT NULL REFERENCES schedule_entries(id),
        original_day TEXT NOT NULL,
        moved_day TEXT,
        moved_start TEXT,
        PRIMARY KEY (entry_id, original_day),
        CHECK ((moved_day IS NULL) = (moved_start IS NULL))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS schedule_continuations (
        previous_id INTEGER PRIMARY KEY REFERENCES schedule_entries(id),
        next_id INTEGER NOT NULL UNIQUE REFERENCES schedule_entries(id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS schedule_entries_owner_day
    ON schedule_entries (owner, first_day)
    """,
    """
    CREATE INDEX IF NOT EXISTS schedule_exceptions_moved_day
    ON schedule_exceptions (moved_day)
    """,
)


def init(conn: sqlite3.Connection) -> None:
    for statement in _SCHEMA:
        conn.execute(statement)


def save_entry(
    conn: sqlite3.Connection,
    owner: int,
    kind: str,
    title: str,
    day: str,
    start: str,
    *,
    period: str = "once",
    until: str | None = None,
    end: str | None = None,
    room: str | None = None,
    teacher: str | None = None,
    lesson_type: str | None = None,
    place: str | None = None,
    note: str | None = None,
) -> int:
    first = date.fromisoformat(day)
    last = _optional_date(until)
    start_time = local_time(start)
    end_time = local_time(end) if end is not None else None
    validate_entry(kind, title, period, first, last, start_time, end_time)

    cursor = conn.execute(
        """
        INSERT INTO schedule_entries
            (owner, kind, title, first_day, start, period, until_day, end,
             room, teacher, lesson_type, place, note)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            owner,
            kind,
            title,
            first.isoformat(),
            format_time(start_time),
            period,
            last.isoformat() if last is not None else None,
            format_time(end_time) if end_time is not None else None,
            room,
            teacher,
            lesson_type,
            place,
            note,
        ),
    )
    return cursor.lastrowid


def entries(conn: sqlite3.Connection, owner: int, day: str) -> list[dict]:
    return entries_between(conn, owner, day, day)


def entries_between(
    conn: sqlite3.Connection, owner: int, start_day: str, end_day: str
) -> list[dict]:
    """Read an inclusive range of effective local dates."""
    start = date.fromisoformat(start_day)
    end = date.fromisoformat(end_day)
    if end < start:
        raise ValueError("Конец периода предшествует началу.")
    start_day, end_day = start.isoformat(), end.isoformat()

    exceptions = conn.execute(
        """
        SELECT s.*, e.original_day, e.moved_day, e.moved_start
        FROM schedule_entries s
        JOIN schedule_exceptions e ON e.entry_id = s.id
        WHERE s.owner = ? AND (
            e.original_day BETWEEN ? AND ? OR e.moved_day BETWEEN ? AND ?
        )
        """,
        (owner, start_day, end_day, start_day, end_day),
    )
    overridden = set()
    cards = []
    for row in exceptions:
        original = row["original_day"]
        overridden.add((row["id"], original))
        moved_day = row["moved_day"]
        if moved_day is not None and start_day <= moved_day <= end_day:
            cards.append(_card(row, original, moved_day, row["moved_start"]))

    series = conn.execute(
        """
        SELECT * FROM schedule_entries
        WHERE owner = ? AND first_day <= ?
          AND (period <> 'once' OR first_day >= ?)
          AND (until_day IS NULL OR until_day >= ?)
          AND (stop_before IS NULL OR stop_before > ?)
        """,
        (owner, end_day, start_day, start_day, start_day),
    )
    for row in series:
        stop = _optional_date(row["stop_before"])
        last = min(end, stop - timedelta(days=1)) if stop is not None else end
        for original in _original_days(row, start, last):
            original_day = original.isoformat()
            if (row["id"], original_day) not in overridden:
                cards.append(
                    _card(row, original_day, original_day, row["start"])
                )
    return sorted(
        cards,
        key=lambda card: (
            card["day"],
            card["start"],
            card["id"],
            card["original_day"],
        ),
    )


def move(
    conn: sqlite3.Connection,
    owner: int,
    entry_id: int,
    original_day: str,
    new_day: str,
    new_start: str,
    scope: str,
) -> tuple[int, ...]:
    """Move a slot and return retired continuation IDs."""
    _validate_scope(scope)
    original = date.fromisoformat(original_day)
    target = date.fromisoformat(new_day)
    original_day, new_day = original.isoformat(), target.isoformat()
    new_start = format_time(local_time(new_start))
    row, exception = _find_occurrence(conn, owner, entry_id, original)
    if (
        scope == "one"
        or row["period"] == "once"
        or not _is_active(row, original)
    ):
        _set_exception(conn, entry_id, original_day, new_day, new_start)
        return ()

    until = _optional_date(row["until_day"]) or date.max
    if target > until:
        raise ValueError("Новая дата выходит за пределы серии.")

    continuation = conn.execute(
        """
        INSERT INTO schedule_entries
            (owner, kind, title, first_day, start, period, until_day,
             end, room, teacher, lesson_type, place, note)
        SELECT owner, kind, title, ?, ?, period, until_day,
               ?, room, teacher, lesson_type, place, note
        FROM schedule_entries WHERE id = ? AND owner = ?
        """,
        (
            new_day,
            new_start,
            shifted_end(row["start"], row["end"], new_start),
            entry_id,
            owner,
        ),
    ).lastrowid
    effective = _effective_slot(row, original_day, exception)
    affected = _cut_tail(
        conn,
        row,
        original_day,
        effective,
        replacement=(continuation, target, until),
    )
    conn.execute(
        """
        INSERT INTO schedule_continuations (previous_id, next_id) VALUES (?, ?)
        """,
        (entry_id, continuation),
    )
    return affected


def cancel(
    conn: sqlite3.Connection,
    owner: int,
    entry_id: int,
    original_day: str,
    scope: str,
) -> tuple[int, ...]:
    """Cancel a slot and return retired continuation IDs."""
    _validate_scope(scope)
    original = date.fromisoformat(original_day)
    original_day = original.isoformat()
    row, exception = _find_occurrence(conn, owner, entry_id, original)
    if (
        scope == "one"
        or row["period"] == "once"
        or not _is_active(row, original)
    ):
        _set_exception(conn, entry_id, original_day, None, None)
        return ()
    return _cut_tail(
        conn, row, original_day, _effective_slot(row, original_day, exception)
    )


def moved_slots(
    conn: sqlite3.Connection, entry_id: int
) -> dict[str, tuple[str, str]]:
    """Map original dates to the surviving local dates and times."""
    rows = conn.execute(
        "SELECT original_day, moved_day, moved_start "
        "FROM schedule_exceptions "
        "WHERE entry_id = ? AND moved_day IS NOT NULL",
        (entry_id,),
    )
    return {day: (target, start) for day, target, start in rows}


def edit_entry(
    conn: sqlite3.Connection,
    owner: int,
    entry_id: int,
    fields: dict,
    *,
    original_day: str | None = None,
) -> dict:
    """Edit a segment using the selected slot as the time reference."""
    if original_day is None:
        row = _find_entry(conn, owner, entry_id)
        visible_start = row["start"]
    else:
        day = date.fromisoformat(original_day)
        row, exception = _find_occurrence(conn, owner, entry_id, day)
        _, visible_start = _effective_slot(row, day.isoformat(), exception)
    if fields.keys() - set(_EDITABLE_FIELDS):
        raise ValueError("Это поле нельзя изменить через редактор карточки.")
    if "title" in fields:
        validate_title(fields["title"])
    if "end" in fields:
        if row["kind"] != "class":
            raise ValueError("Время окончания можно изменить только у пары.")
        end = local_time(fields["end"])
        if end == local_time(visible_start):
            raise ValueError("Время начала и окончания должны различаться.")
        base_end = shifted_end(visible_start, format_time(end), row["start"])
        fields = {**fields, "end": base_end}
    if fields:
        assignments = ", ".join(f"{field} = ?" for field in fields)
        conn.execute(
            f"UPDATE schedule_entries SET {assignments} "
            "WHERE id = ? AND owner = ?",
            (*fields.values(), entry_id, owner),
        )
    return {**row, **fields}


def _optional_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value is not None else None


def _original_days(row, start, end):
    return occurrence_days(
        date.fromisoformat(row["first_day"]),
        row["period"],
        _optional_date(row["until_day"]),
        start,
        end,
    )


def _card(row, original_day, day, start):
    until = row["until_day"]
    if row["stop_before"] is not None:
        stop = date.fromisoformat(row["stop_before"])
        if stop > date.min:
            cutoff = (stop - timedelta(days=1)).isoformat()
            until = min(until, cutoff) if until is not None else cutoff
    return {
        "id": row["id"],
        "kind": row["kind"],
        "period": row["period"],
        "until": until,
        "day": day,
        "original_day": original_day,
        "start": start,
        "end": shifted_end(row["start"], row["end"], start),
        **{field: row[field] for field in DESCRIPTION_FIELDS},
    }


def _validate_scope(scope):
    if scope not in ("one", "following"):
        raise ValueError("Неизвестная область изменения.")


def _find_entry(conn, owner, entry_id):
    row = conn.execute(
        "SELECT * FROM schedule_entries WHERE id = ? AND owner = ?",
        (entry_id, owner),
    ).fetchone()
    if row is None:
        raise LookupError("Запись не найдена.")
    return row


def _find_occurrence(conn, owner, entry_id, day):
    row = _find_entry(conn, owner, entry_id)
    exception = conn.execute(
        """
        SELECT moved_day, moved_start FROM schedule_exceptions
        WHERE entry_id = ? AND original_day = ?
        """,
        (entry_id, day.isoformat()),
    ).fetchone()
    if exception is not None:
        if exception["moved_day"] is None:
            raise LookupError("Вхождение уже отменено.")
    elif not _is_active(row, day):
        raise LookupError("Вхождение не найдено.")
    return row, exception


def _is_active(row, day):
    stop = _optional_date(row["stop_before"])
    return (stop is None or day < stop) and next(
        _original_days(row, day, day), None
    ) is not None


def _effective_slot(row, original_day, exception):
    if exception is not None:
        return exception["moved_day"], exception["moved_start"]
    return original_day, row["start"]


def _set_exception(conn, entry_id, original_day, day, start):
    conn.execute(
        """
        INSERT INTO schedule_exceptions
            (entry_id, original_day, moved_day, moved_start)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (entry_id, original_day) DO UPDATE SET
            moved_day = excluded.moved_day, moved_start = excluded.moved_start
        """,
        (entry_id, original_day, day, start),
    )


def _continuations(conn, entry_id):
    return conn.execute(
        """
        WITH RECURSIVE following (id, depth) AS (
            SELECT next_id, 1 FROM schedule_continuations WHERE previous_id = ?
            UNION ALL
            SELECT link.next_id, following.depth + 1
            FROM schedule_continuations link JOIN following
            ON link.previous_id = following.id
        )
        SELECT s.* FROM following
        JOIN schedule_entries s ON s.id = following.id
        ORDER BY following.depth
        """,
        (entry_id,),
    ).fetchall()


def _tail_exceptions(conn, entry_id, start, stop):
    return conn.execute(
        """
        SELECT original_day, moved_day, moved_start
        FROM schedule_exceptions
        WHERE entry_id = ? AND original_day >= ?
          AND (? IS NULL OR original_day < ?)
        """,
        (entry_id, start, stop, stop),
    ).fetchall()


def _cut_tail(conn, selected, original_day, effective, replacement=None):
    """Close each segment and carry overrides onto a replacement.

    Original dates define the cadence. The effective slot determines
    which moved occurrences already belong to the retained history.
    """
    continuations = _continuations(conn, selected["id"])
    offset = 0
    for row in (selected, *continuations):
        entry_id = row["id"]
        start = (
            original_day if entry_id == selected["id"] else row["first_day"]
        )
        stop = row["stop_before"]
        first = date.fromisoformat(start)
        exceptions = _tail_exceptions(conn, entry_id, start, stop)
        for day, moved_day, moved_start in exceptions:
            if entry_id == selected["id"] and day == original_day:
                _delete_exception(conn, entry_id, day)
                continue
            moved = moved_day, moved_start
            in_history = moved_day is not None and moved < effective
            if not in_history:
                _delete_exception(conn, entry_id, day)
            if replacement is not None:
                days = offset + (date.fromisoformat(day) - first).days
                _carry_exception(
                    conn,
                    replacement,
                    days,
                    (None, None) if in_history else moved,
                )

        conn.execute(
            "UPDATE schedule_entries SET stop_before = ? WHERE id = ?",
            (start, entry_id),
        )
        conn.execute(
            "DELETE FROM schedule_continuations WHERE previous_id = ?",
            (entry_id,),
        )
        if stop is not None:
            offset += (date.fromisoformat(stop) - first).days

    if replacement is not None and stop is not None:
        # Preserve a previous cancellation at the end of the chain.
        entry_id, target, _ = replacement
        if offset <= (date.max - target).days:
            cutoff = (target + timedelta(days=offset)).isoformat()
            conn.execute(
                "UPDATE schedule_entries SET stop_before = ? WHERE id = ?",
                (cutoff, entry_id),
            )

    return tuple(row["id"] for row in continuations)


def _delete_exception(conn, entry_id, day):
    conn.execute(
        "DELETE FROM schedule_exceptions "
        "WHERE entry_id = ? AND original_day = ?",
        (entry_id, day),
    )


def _carry_exception(conn, replacement, days, moved):
    entry_id, target, until = replacement
    if days <= (until - target).days:
        day = target + timedelta(days=days)
        _set_exception(conn, entry_id, day.isoformat(), *moved)
