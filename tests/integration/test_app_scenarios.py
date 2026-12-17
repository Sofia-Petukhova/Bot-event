from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from bot.bootstrap import build_app
from bot.db import reminders


@pytest.fixture
def app(tmp_path):
    now = datetime(2026, 11, 25, 5, 30, tzinfo=timezone.utc)
    app = build_app(tmp_path / "planner.db", lambda: now)
    app.set_zone(1, "Asia/Krasnoyarsk")
    app.set_zone(2, "Europe/Moscow")
    return app


def queue(app):
    with app.db.transaction() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "select * from reminders where status='pending'"
            )
        ]


def test_optional_deadline_and_completion_under_deadline_date(app):
    a = app.save_task(1, "Прочитать статью")
    assert app.tasks(1)[0]["urgency"] == "none"
    assert not queue(app)
    assert not app.agenda(1, "2026-11-25")["tasks"]
    app.complete(1, a)
    assert app.tasks(1, done=True)[0]["id"] == a

    b = app.save_task(1, "Отчет", "2026-11-27")
    assert len(queue(app)) == 2
    assert all(
        row["text"] == "Дело: Отчет\nСрок: 2026-11-27 до конца дня"
        for row in queue(app)
    )
    app.complete(1, b)
    assert not queue(app)
    archived = app.agenda(1, "2026-11-27")
    assert archived["tasks"][0]["done"]
    assert not app.agenda(2, "2026-11-27")["tasks"]


def test_atomic_move_and_one_reminder_left(app, monkeypatch):
    key = app.save_entry(1, "event", "Консультация", "2026-11-25", "14:00")
    before = queue(app)
    assert len(before) == 1

    def fail(*args):
        raise RuntimeError("ошибка очереди")

    with monkeypatch.context() as context:
        context.setattr(app.schedule.queue, "ensure", fail)
        with pytest.raises(RuntimeError):
            app.move(1, key, "2026-11-25", "2026-11-26", "15:00", "one")
    assert app.entries(1, "2026-11-25")[0]["id"] == key
    assert not app.entries(1, "2026-11-26")
    assert queue(app) == before

    app.move(1, key, "2026-11-25", "2026-11-26", "15:00", "one")
    assert not app.entries(1, "2026-11-25")
    assert len(queue(app)) == 2
    app.schedule.refill()
    assert len(queue(app)) == 2


def test_two_users_local_due_dates(app):
    for owner in (1, 2):
        app.save_task(owner, "Учеба", "2026-11-26")
    # 12:30 in Krasnoyarsk and 08:30 in Moscow. The Moscow student still
    # has both local 09:00 reminders ahead.
    assert len(queue(app)) == 3


def test_biweekly_lesson_without_notifications(app):
    lesson = app.save_entry(
        1,
        "class",
        "Проектирование",
        "2026-11-25",
        "12:00",
        period="biweekly",
        until="2026-12-23",
        end="13:30",
        lesson_type="Консультация",
    )
    app.move(1, lesson, "2026-12-09", "2026-12-10", "10:00", "one")
    app.cancel(1, lesson, "2026-12-23", "one")
    assert app.entries(1, "2026-12-10")[0]["end"] == "11:30"
    assert not app.entries(1, "2026-12-23")
    assert not queue(app)


def test_old_timezone_button_cannot_reschedule_saved_items(app):
    app.save_task(1, "Отчет", "2026-11-27", "12:00")
    original = queue(app)
    with pytest.raises(ValueError):
        app.set_zone(1, "Europe/Moscow")
    assert app.zone(1) == "Asia/Krasnoyarsk"
    assert queue(app) == original


def test_change_zone_replans_only_owners_open_tasks_and_events(app):
    app.save_task(1, "Отчет", "2026-11-26", "16:00")
    app.save_task(1, "Работа", "2026-11-26")
    done = app.save_task(1, "Зачет", "2026-11-26", "12:00")
    app.complete(1, done)
    app.save_entry(1, "event", "Клуб", "2026-11-26", "17:00")
    app.save_task(2, "Семинар", "2026-11-27")
    other = [r for r in queue(app) if r["owner"] == 2]
    app.change_zone(1, "Europe/Moscow")
    assert app.zone(1) == "Europe/Moscow"
    assert [r for r in queue(app) if r["owner"] == 2] == other
    expected = [(25, 6), (25, 13), (25, 14), (26, 6), (26, 12), (26, 13)]
    assert sorted(
        r["scheduled_at"] for r in queue(app) if r["owner"] == 1
    ) == [
        datetime(2026, 11, day, hour, tzinfo=timezone.utc).timestamp()
        for day, hour in expected
    ]


def test_zone_change_rolls_back_on_queue_failure(app, monkeypatch):
    app.save_task(1, "Отчет", "2026-11-26", "16:00")
    original = queue(app)

    def fail(*args):
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(reminders, "ensure", fail)
    with pytest.raises(RuntimeError, match="queue unavailable"):
        app.change_zone(1, "Europe/Moscow")
    assert app.zone(1) == "Asia/Krasnoyarsk"
    assert queue(app) == original


def test_event_following_cancellation_removes_descendant_notices(tmp_path):
    app = build_app(
        tmp_path / "series.db",
        lambda: datetime(2026, 12, 6, 5, tzinfo=timezone.utc),
    )
    app.set_zone(1, "Europe/Moscow")
    key = app.save_entry(
        1, "event", "Семинар", "2026-11-23", "15:00", "weekly"
    )
    app.move(1, key, "2026-12-07", "2026-12-08", "15:00", "following")
    assert queue(app)
    app.cancel(1, key, "2026-11-30", "following")
    assert not app.entries(1, "2026-12-08")
    assert not queue(app)


def test_daily_refill_reaches_next_week_without_opening_chat(tmp_path):
    time = [datetime(2026, 11, 21, 6, tzinfo=timezone.utc)]
    app = build_app(tmp_path / "refill.db", lambda: time[0])
    app.set_zone(1, "Asia/Krasnoyarsk")
    app.save_entry(1, "event", "Семинар", "2026-11-30", "16:00", "weekly")
    assert not queue(app)
    time[0] = datetime(2026, 11, 28, 6, tzinfo=timezone.utc)
    app.schedule.refill()
    assert len(queue(app)) == 2


def test_agenda_orders_events_and_groups_overdue_only_on_today(app):
    app.save_entry(1, "event", "Встреча", "2026-11-25", "17:00")
    app.save_entry(1, "class", "Пара", "2026-11-25", "10:00", end="11:30")
    old = app.save_task(1, "Просрочено", "2026-11-24")
    result = app.agenda(1, "2026-11-25", today=True)
    assert [e["title"] for e in result["entries"]] == ["Пара", "Встреча"]
    assert [r["id"] for r in result["overdue"]] == [old]
    assert not app.agenda(1, "2026-11-25")["overdue"]


def test_complete_only_once_and_only_by_owner(app):
    task = app.save_task(1, "Доклад", "2026-11-27")
    assert app.complete(2, task) is False
    assert app.complete(1, task + 1) is False
    assert len(queue(app)) == 2
    assert app.complete(1, task) is True
    assert app.complete(1, task) is False
    assert not queue(app)


def test_completed_at_uses_application_clock(app):
    app.complete(1, app.save_task(1, "Доклад"))
    [done] = app.tasks(1, done=True)
    assert done["completed_at"] == "2026-11-25T05:30:00+00:00"


def test_cancel_keeps_reminder_for_earlier_moved_occurrence(app):
    series = app.save_entry(
        1, "event", "Клуб", "2026-11-27", "14:00", period="weekly"
    )
    app.move(1, series, "2026-12-04", "2026-11-25", "14:00", "one")
    key = f"{series}:2026-12-04"
    [moved] = [row for row in queue(app) if row["key"] == key]
    app.cancel(1, series, "2026-11-27", "following")
    assert app.entries(1, "2026-11-25")
    assert not app.entries(1, "2026-11-27")
    assert queue(app) == [moved]


@pytest.mark.parametrize("kind", ["task", "event"])
def test_edit_keeps_pending_retry_with_updated_text(tmp_path, kind):
    now = datetime(2026, 12, 17, 10, 50, tzinfo=timezone.utc)
    app = build_app(tmp_path / "retry.db", lambda: now)
    app.set_zone(1, "UTC")
    day = "2026-12-17"
    if kind == "event":
        key = app.save_entry(1, kind, "Клуб", day, "12:00")
    else:
        key = app.save_task(1, "Клуб", day, "12:00")
    now = now.replace(hour=11, minute=0)
    retry = now + timedelta(seconds=30)
    with closing(app.db.connect()) as conn, conn:
        notice = reminders.claim_due(conn, now)
        reminders.retry(conn, notice["id"], retry)
    now += timedelta(seconds=5)
    if kind == "event":
        app.edit_entry(1, key, {"title": "Семинар", "place": "Зал"})
    else:
        app.save_task(1, "Семинар", day, "12:00", task_id=key)
    [row] = queue(app)
    assert row["id"] == notice["id"]
    assert row["next_attempt_at"] == retry.timestamp()
    assert "Семинар" in row["text"]
    if kind == "event":
        assert "Зал" in row["text"]


def test_edited_series_updates_text_for_moved_slot(app):
    key = app.save_entry(
        1, "event", "Клуб", "2026-11-26", "15:00", period="weekly"
    )
    app.move(1, key, "2026-12-03", "2026-11-27", "16:00", "one")
    before = {r["id"]: r["scheduled_at"] for r in queue(app)}
    app.edit_entry(1, key, {"title": "Кружок"})
    rows = queue(app)
    assert {r["id"]: r["scheduled_at"] for r in rows} == before
    for row in rows:
        assert "Кружок" in row["text"]
        if row["key"].endswith("2026-12-03"):
            assert "2026-11-27 в 16:00" in row["text"]


def test_task_deadline_change_replaces_old_notices(app):
    task = app.save_task(1, "Отчет", "2026-11-26", "16:00")
    app.save_task(1, "Отчет", "2026-11-27", "16:00", task_id=task)
    assert len(queue(app)) == 2
    assert all("2026-11-27" in row["text"] for row in queue(app))
    app.save_task(1, "Отчет", task_id=task)
    assert not queue(app)


def test_task_and_agenda_use_the_same_canonical_date(app):
    task = app.save_task(1, "Отчет", "20261127", "16:00")
    [item] = app.agenda(1, "2026-11-27")["tasks"]
    assert item["id"] == task
    assert all("2026-11-27" in row["text"] for row in queue(app))


def test_task_card_lookup_checks_owner_and_status(app):
    task = app.save_task(1, "Отчет", "2026-11-26")
    assert app.task(1, task) == app.tasks(1)[0]
    assert app.task(2, task) is None
    assert app.task(1, task, done=True) is None
    app.complete(1, task)
    assert app.task(1, task) is None
    assert app.task(1, task, done=True) == app.tasks(1, done=True)[0]


def test_today_separates_overdue_but_keeps_completed_tasks(app):
    overdue = app.save_task(1, "Рано", "2026-11-25", "12:00")
    future = app.save_task(1, "Позже", "2026-11-25", "14:00")
    done = app.save_task(1, "Готово", "2026-11-25")
    app.complete(1, done)
    app.save_task(1, "Завтра", "2026-11-26")
    summary = app.agenda(1, "2026-11-25", today=True)
    assert [r["id"] for r in summary["tasks"]] == [future, done]
    assert [r["id"] for r in summary["overdue"]] == [overdue]


def test_edit_adds_newly_upcoming_notices_before_hourly_refill(tmp_path):
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    app = build_app(tmp_path / "edit.db", lambda: now)
    app.set_zone(1, "UTC")
    key = app.save_entry(1, "event", "Клуб", "2026-12-21", "13:00")
    assert not queue(app)
    now += timedelta(days=1)
    app.edit_entry(1, key, {"title": "Семинар"})
    assert len(queue(app)) == 2
    assert all("Семинар" in row["text"] for row in queue(app))


def test_cancel_series_preserves_retry_for_retired_segment(tmp_path):
    now = datetime(2026, 12, 17, 10, 50, tzinfo=timezone.utc)
    app = build_app(tmp_path / "series.db", lambda: now)
    app.set_zone(1, "UTC")
    key = app.save_entry(
        1, "event", "Клуб", "2026-12-19", "14:00", period="weekly"
    )
    app.move(1, key, "2026-12-26", "2026-12-27", "14:00", "following")
    segment = app.entries(1, "2026-12-27")[0]["id"]
    app.move(1, segment, "2026-12-27", "2026-12-17", "12:00", "one")
    now = now.replace(hour=11, minute=0)
    retry = now + timedelta(seconds=30)
    with closing(app.db.connect()) as conn, conn:
        notice = reminders.claim_due(conn, now)
        reminders.retry(conn, notice["id"], retry)
    app.cancel(1, key, "2026-12-19", "following")
    [kept] = queue(app)
    assert kept["id"] == notice["id"]
    assert kept["next_attempt_at"] == retry.timestamp()
    assert app.entries(1, "2026-12-17")[0]["id"] == segment


@pytest.mark.parametrize(
    ("title", "day", "time"),
    [
        ("  ", None, None),
        ("Отчет", None, "12:00"),
        ("Отчет", "2026-02-29", None),
        ("Отчет", "2026-11-25", "12:00+03:00"),
    ],
)
def test_invalid_task_does_not_change_storage(app, title, day, time):
    with pytest.raises(ValueError):
        app.save_task(1, title, day, time)
    assert app.tasks(1) == []
    assert not queue(app)


def test_restart_keeps_overdue_pending_notices_and_skips_sent(tmp_path):
    path = tmp_path / "restart.db"
    now = datetime(2026, 12, 17, 7, tzinfo=timezone.utc)
    app = build_app(path, lambda: now)
    app.set_zone(1, "UTC")
    task = app.save_task(1, "Доклад", "2026-12-18", "12:00")
    now += timedelta(days=5)

    restarted = build_app(path, lambda: now)
    with closing(restarted.db.connect()) as conn, conn:
        first = reminders.claim_due(conn, now)
        assert first["key"] == str(task)
        reminders.finish(conn, first["id"], "sent")
    with closing(restarted.db.connect()) as conn, conn:
        second = reminders.claim_due(conn, now)
        assert second["id"] != first["id"]
        reminders.finish(conn, second["id"], "sent")
    assert not queue(restarted)
