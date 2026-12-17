"""SQLite queue for scheduled deliveries."""

from datetime import datetime


def init(conn):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY,
            owner INTEGER NOT NULL,
            kind TEXT NOT NULL,
            key TEXT NOT NULL,
            scheduled_at REAL NOT NULL,
            next_attempt_at REAL NOT NULL,
            text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            UNIQUE (owner, kind, key, scheduled_at)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS reminders_ready "
        "ON reminders (next_attempt_at, id) WHERE status = 'pending'"
    )


def ensure(
    conn, owner: int, kind: str, key: str, notices: list[tuple[datetime, str]]
) -> None:
    """Insert missing times without changing any existing delivery."""
    conn.executemany(
        """
        INSERT INTO reminders
            (owner, kind, key, scheduled_at, next_attempt_at, text)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(owner, kind, key, scheduled_at) DO NOTHING
        """,
        (
            (owner, kind, key, moment.timestamp(), moment.timestamp(), text)
            for moment, text in notices
        ),
    )


def replace(
    conn, owner: int, kind: str, key: str, notices: list[tuple[datetime, str]]
) -> None:
    """Retain delivery state for times shared by both schedules."""
    scheduled = {moment.timestamp(): text for moment, text in notices}
    if not scheduled:
        _cancel(
            conn,
            "owner = ? AND kind = ? AND key = ?",
            (owner, kind, key),
        )
        return

    conn.executemany(
        """
        INSERT INTO reminders
            (owner, kind, key, scheduled_at, next_attempt_at, text)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(owner, kind, key, scheduled_at)
        DO UPDATE SET text = excluded.text
        WHERE reminders.status = 'pending'
        """,
        (
            (owner, kind, key, timestamp, timestamp, text)
            for timestamp, text in scheduled.items()
        ),
    )
    pending = conn.execute(
        "SELECT id, scheduled_at FROM reminders "
        "WHERE owner = ? AND kind = ? AND key = ? "
        "AND status IN ('pending', 'sending')",
        (owner, kind, key),
    ).fetchall()
    for row in pending:
        if row["scheduled_at"] not in scheduled:
            _cancel(conn, "id = ?", (row["id"],))


def update_text(conn, owner: int, kind: str, key: str, text: str) -> None:
    """Keep the original delivery time and any pending retry."""
    conn.execute(
        "UPDATE reminders SET text = ? "
        "WHERE owner = ? AND kind = ? AND key = ? "
        "AND status IN ('pending', 'sending')",
        (text, owner, kind, key),
    )


def active_days(conn, owner: int, entry_id: int) -> set[str]:
    """Original dates with outstanding deliveries for one segment."""
    prefix = f"{entry_id}:"
    rows = conn.execute(
        "SELECT DISTINCT key FROM reminders "
        "WHERE owner = ? AND kind = 'event' AND key LIKE ? "
        "AND status IN ('pending', 'sending')",
        (owner, prefix + "%"),
    )
    return {row["key"].removeprefix(prefix) for row in rows}


def clear_series(
    conn, owner: int, entry_id: int, from_day: str, *, keep=()
) -> None:
    """Cancel a tail except for overrides retained by the calendar."""
    for day in active_days(conn, owner, entry_id):
        if day >= from_day and day not in keep:
            replace(conn, owner, "event", f"{entry_id}:{day}", [])


def _cancel(conn, where: str, params: tuple) -> None:
    conn.execute(
        f"DELETE FROM reminders WHERE status = 'pending' AND {where}", params
    )
    # An in-flight delivery may succeed. Prevent further retries.
    conn.execute(
        "UPDATE reminders SET status = 'cancelled' "
        f"WHERE status = 'sending' AND {where}",
        params,
    )


def clear_future(conn, owner: int, now: datetime) -> None:
    """Keep past attempts and delivery history on zone changes."""
    conn.execute(
        "DELETE FROM reminders WHERE owner=? AND status='pending' "
        "AND scheduled_at>?",
        (owner, now.timestamp()),
    )


def delivery_history(conn, owner, since, now):
    return conn.execute(
        "SELECT kind,key,scheduled_at FROM reminders WHERE owner=? "
        "AND scheduled_at>=? AND status<>'cancelled' "
        "AND (scheduled_at<=? OR status<>'pending')",
        (owner, since.timestamp(), now.timestamp()),
    ).fetchall()


def cover(conn, owner, kind, key, at):
    """Reserve a shifted alert whose earlier equivalent was handled."""
    conn.execute(
        "INSERT INTO reminders "
        "(owner,kind,key,scheduled_at,next_attempt_at,text,status) "
        "VALUES (?,?,?,?,?,'','covered') "
        "ON CONFLICT(owner,kind,key,scheduled_at) DO NOTHING",
        (owner, kind, key, at.timestamp(), at.timestamp()),
    )


def clear_date_only(conn, owner, now):
    conn.execute(
        "DELETE FROM reminders WHERE owner=? AND kind='task' "
        "AND status='pending' AND scheduled_at>? AND key IN "
        "(SELECT CAST(id AS TEXT) FROM tasks WHERE owner=? "
        "AND due_time IS NULL AND done=0)",
        (owner, now.timestamp(), owner),
    )


def pending_events(conn, owner):
    rows = conn.execute(
        "SELECT DISTINCT key FROM reminders WHERE owner=? AND kind='event' "
        "AND status IN ('pending','sending')",
        (owner,),
    )
    return [tuple(row[0].split(":", 1)) for row in rows]


def recover_interrupted(conn) -> int:
    """Mark interrupted deliveries as unknown to avoid duplicates."""
    cursor = conn.execute(
        "UPDATE reminders SET status = 'unknown' WHERE status = 'sending'"
    )
    return cursor.rowcount


def claim_due(conn, now: datetime):
    """Claim one due row while holding the SQLite writer lock."""
    conn.execute("BEGIN IMMEDIATE")
    notice = conn.execute(
        "SELECT id, owner, kind, key, text FROM reminders "
        "WHERE status = 'pending' AND next_attempt_at <= ? "
        "ORDER BY next_attempt_at, id LIMIT 1",
        (now.timestamp(),),
    ).fetchone()
    if notice is not None:
        conn.execute(
            "UPDATE reminders SET status = 'sending' WHERE id = ?",
            (notice["id"],),
        )
    return notice


def finish(conn, notice_id: int, status: str) -> None:
    conn.execute(
        "UPDATE reminders SET status = ? WHERE id = ? "
        "AND status IN ('sending', 'cancelled')",
        (status, notice_id),
    )


def retry(conn, notice_id: int, at: datetime) -> None:
    conn.execute(
        "UPDATE reminders SET status = 'pending', next_attempt_at = ? "
        "WHERE id = ? AND status = 'sending'",
        (at.timestamp(), notice_id),
    )
