import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from bot.db import reminders, tasks
from bot.main import build_app

MOMENT = datetime(2026, 11, 27, 2, tzinfo=timezone.utc)


@pytest.fixture
def conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    tasks.init(conn)
    reminders.init(conn)
    yield conn
    conn.close()


def test_completion_preserves_deadline_and_includes_tasks_without_deadlines(
    conn,
):
    dated = tasks.save(conn, 1, "Отчет", "2026-11-27", None)
    undated = tasks.save(conn, 1, "Конспект", None, None)
    tasks.complete(conn, 1, dated, MOMENT)
    tasks.complete(conn, 1, undated, MOMENT)
    assert tasks.list_tasks(conn, 1, False) == []
    completed = {task["id"]: task for task in tasks.list_tasks(conn, 1, True)}
    assert completed[dated]["due_date"] == "2026-11-27"
    assert completed[undated]["due_date"] is None
    assert (
        datetime.fromisoformat(completed[dated]["completed_at"])
        .utcoffset()
        .total_seconds()
        == 0
    )


def test_tasks_are_private_and_can_be_edited_in_place(conn):
    task_id = tasks.save(conn, 1, "Конспект", None, None)
    with pytest.raises(LookupError):
        tasks.save(conn, 2, "Чужое изменение", "2026-11-26", "12:00", task_id)
    tasks.complete(conn, 2, task_id, MOMENT)
    assert tasks.list_tasks(conn, 2, False) == []
    assert (
        tasks.save(conn, 1, "Доклад", "2026-11-27", "16:00", task_id)
        == task_id
    )
    [task] = tasks.list_tasks(conn, 1, False)
    assert (task["id"], task["title"], task["due_date"], task["due_time"]) == (
        task_id,
        "Доклад",
        "2026-11-27",
        "16:00",
    )


def test_task_dates_are_stored_in_calendar_format(conn):
    tasks.save(conn, 1, "  Отчет  ", "20261127", "16:00")
    [task] = tasks.list_tasks(conn, 1, False)
    assert task["title"] == "Отчет"
    assert task["due_date"] == "2026-11-27"


def test_scheduling_deduplicates_and_can_cancel_a_task(conn):
    reminders.replace(conn, 1, "task", "8", [(MOMENT, "Конспект")] * 2)
    reminders.replace(conn, 1, "task", "8", [(MOMENT, "Доклад")])
    rows = conn.execute("SELECT text FROM reminders").fetchall()
    assert [row["text"] for row in rows] == ["Доклад"]
    reminders.replace(conn, 1, "task", "8", [])
    assert conn.execute("SELECT COUNT(*) FROM reminders").fetchone()[0] == 0


def test_clear_series_matches_only_owner_entry_and_original_date_range(conn):
    for owner, key in [
        (1, "2:2026-11-26"),
        (1, "2:2026-11-27"),
        (1, "2:2026-11-28"),
        (1, "20:2026-11-27"),
        (2, "2:2026-11-27"),
    ]:
        reminders.replace(conn, owner, "event", key, [(MOMENT, key)])
    reminders.clear_series(conn, 1, 2, "2026-11-27")
    rows = conn.execute("SELECT owner, key FROM reminders").fetchall()
    assert {(row["owner"], row["key"]) for row in rows} == {
        (1, "2:2026-11-26"),
        (1, "20:2026-11-27"),
        (2, "2:2026-11-27"),
    }


def test_task_and_reminder_changes_roll_back_together(conn):
    with pytest.raises(RuntimeError, match="откат"), conn:
        task_id = tasks.save(conn, 1, "Отчет", "2026-11-27", None)
        reminders.replace(conn, 1, "task", str(task_id), [(MOMENT, "Отчет")])
        raise RuntimeError("откат")
    assert tasks.list_tasks(conn, 1, False) == []
    assert conn.execute("SELECT COUNT(*) FROM reminders").fetchone()[0] == 0


def test_ensure_adds_new_times_and_preserves_pending_or_sent_rows(conn):
    later = MOMENT + timedelta(hours=1)
    last = MOMENT + timedelta(hours=2)
    reminders.replace(
        conn, 1, "event", "8:2026-11-27", [(MOMENT, "a"), (later, "b")]
    )
    conn.execute("UPDATE reminders SET status = 'sent' WHERE text = 'a'")
    reminders.ensure(
        conn, 1, "event", "8:2026-11-27", [(MOMENT, "a new"), (last, "c")] * 2
    )
    rows = conn.execute("SELECT text, status FROM reminders").fetchall()
    assert {tuple(row) for row in rows} == {
        ("a", "sent"),
        ("b", "pending"),
        ("c", "pending"),
    }


def test_completed_task_cannot_be_rescheduled_from_an_old_dialog(conn):
    task_id = tasks.save(conn, 1, "Отчет", "2026-11-27", None)
    tasks.complete(conn, 1, task_id, MOMENT)
    with pytest.raises(LookupError):
        tasks.save(conn, 1, "Отчет", "2026-11-28", None, task_id)
    [task] = tasks.list_tasks(conn, 1, True)
    assert task["due_date"] == "2026-11-27"


def test_open_lists_read_existing_extreme_deadlines_in_different_time_zones(
    tmp_path,
):
    path = tmp_path / "existing-tasks.sqlite"
    app = build_app(path, lambda: MOMENT)
    for owner, zone in [(1, "Etc/GMT-14"), (2, "Etc/GMT+5")]:
        app.set_zone(owner, zone)
        with app.db.transaction(write=True) as conn:
            tasks.save(conn, owner, "Давний срок", "0001-01-01", "00:00")
            tasks.save(conn, owner, "Дальний срок", "9999-12-31", None)
            tasks.save(conn, owner, "Обычный срок", "2026-11-28", None)

    reopened = build_app(path, lambda: MOMENT)
    for owner in (1, 2):
        assert [row["urgency"] for row in reopened.tasks(owner)] == [
            "overdue",
            "later",
            "soon",
        ]
