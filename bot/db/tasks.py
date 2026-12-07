"""SQLite persistence for private tasks."""

from __future__ import annotations

from datetime import datetime, timezone
from sqlite3 import Connection

from bot.tasks import task_values


def init(conn: Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY,
            owner INTEGER NOT NULL,
            title TEXT NOT NULL,
            due_date TEXT,
            due_time TEXT,
            done INTEGER NOT NULL DEFAULT 0,
            completed_at TEXT,
            CHECK (due_date IS NOT NULL OR due_time IS NULL)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS tasks_owner_done "
        "ON tasks (owner, done, id)"
    )


def save(
    conn: Connection,
    owner: int,
    title: str,
    due_date: str | None,
    due_time: str | None,
    task_id: int | None = None,
) -> int:
    values = task_values(title, due_date, due_time)
    if task_id is None:
        cursor = conn.execute(
            "INSERT INTO tasks(owner, title, due_date, due_time) "
            "VALUES (?, ?, ?, ?)",
            (owner, *values),
        )
        return cursor.lastrowid

    cursor = conn.execute(
        "UPDATE tasks SET title = ?, due_date = ?, due_time = ? "
        "WHERE owner = ? AND id = ? AND done = 0",
        (*values, owner, task_id),
    )
    if cursor.rowcount == 0:
        raise LookupError("Открытое дело не найдено.")
    return task_id


def get_task(conn: Connection, owner: int, task_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM tasks WHERE owner = ? AND id = ?", (owner, task_id)
    ).fetchone()
    return dict(row, done=bool(row["done"])) if row else None


def list_tasks(conn: Connection, owner: int, done: bool) -> list[dict]:
    rows = conn.execute(
        "SELECT id, owner, title, due_date, due_time, done, completed_at "
        "FROM tasks WHERE owner = ? AND done = ? ORDER BY id",
        (owner, done),
    )
    return [dict(row, done=bool(row["done"])) for row in rows]


def for_day(
    conn: Connection, owner: int, day: str, include_earlier: bool
) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM tasks WHERE owner = ? "
        "AND (due_date = ? OR (? AND done = 0 AND due_date < ?)) "
        "ORDER BY done, id",
        (owner, day, include_earlier, day),
    )
    return [dict(row, done=bool(row["done"])) for row in rows]


def complete(
    conn: Connection, owner: int, task_id: int, completed_at: datetime
) -> bool:
    """Record completion once, preserving the deadline."""
    cursor = conn.execute(
        "UPDATE tasks SET done = 1, completed_at = ? "
        "WHERE owner = ? AND id = ? AND done = 0",
        (completed_at.astimezone(timezone.utc).isoformat(), owner, task_id),
    )
    return cursor.rowcount == 1
