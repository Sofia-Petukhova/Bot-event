"""SQLite persistence for private tasks."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from sqlite3 import Connection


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
        "CREATE INDEX IF NOT EXISTS tasks_owner_done ON tasks (owner, done, id)"
    )


def save(
    conn: Connection,
    owner: int,
    title: str,
    due_date: str | None,
    due_time: str | None,
    task_id: int | None = None,
) -> int:
    title = title.strip()
    if not title:
        raise ValueError("Введите название дела.")
    if due_date is not None:
        date.fromisoformat(due_date)
    if due_time is not None and (
        due_date is None or time.fromisoformat(due_time).tzinfo is not None
    ):
        raise ValueError("Для дедлайна укажите дату и местное время без смещения.")

    if task_id is None:
        cursor = conn.execute(
            "INSERT INTO tasks(owner, title, due_date, due_time) VALUES (?, ?, ?, ?)",
            (owner, title, due_date, due_time),
        )
        return cursor.lastrowid

    cursor = conn.execute(
        "UPDATE tasks SET title = ?, due_date = ?, due_time = ? "
        "WHERE owner = ? AND id = ? AND done = 0",
        (title, due_date, due_time, owner, task_id),
    )
    if cursor.rowcount == 0:
        raise LookupError("Открытое дело не найдено.")
    return task_id


def list_tasks(conn: Connection, owner: int, done: bool) -> list[dict]:
    rows = conn.execute(
        "SELECT id, owner, title, due_date, due_time, done, completed_at "
        "FROM tasks WHERE owner = ? AND done = ? ORDER BY id",
        (owner, done),
    )
    return [dict(row, done=bool(row["done"])) for row in rows]


def complete(conn: Connection, owner: int, task_id: int) -> bool:
    """Set the completion timestamp once and keep the original deadline."""
    cursor = conn.execute(
        "UPDATE tasks SET done = 1, completed_at = ? "
        "WHERE owner = ? AND id = ? AND done = 0",
        (datetime.now(timezone.utc).isoformat(), owner, task_id),
    )
    return cursor.rowcount == 1
