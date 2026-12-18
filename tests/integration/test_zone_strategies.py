import sqlite3
from contextlib import closing
from datetime import datetime, timezone

import pytest

from bot.bootstrap import build_app

MSK = "Europe/Moscow"
KRS = "Asia/Krasnoyarsk"
DAY = "2026-12-20"
NEXT = "2026-12-21"
NOW = datetime(2026, 12, 19, 0, tzinfo=timezone.utc)


@pytest.fixture
def planner(tmp_path):
    app = build_app(tmp_path / "trip.db", lambda: NOW)
    app.set_zone(1, MSK)
    return app


def pending(app):
    with app.db.transaction() as conn:
        return [
            (r["scheduled_at"], r["text"])
            for r in conn.execute(
                "SELECT * FROM reminders WHERE status='pending' "
                "AND owner=1 ORDER BY scheduled_at, key"
            )
        ]


def starts(app, day=DAY):
    return [item["start"] for item in app.entries(1, day)]


def test_upgrade_legacy_tasks_is_repeatable(tmp_path):
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript("""
            CREATE TABLE profiles(owner INTEGER PRIMARY KEY,zone TEXT);
            INSERT INTO profiles VALUES (1,'Europe/Moscow'),(2,'UTC');
            CREATE TABLE tasks(
                id INTEGER PRIMARY KEY,owner INTEGER,title TEXT,
                due_date TEXT,due_time TEXT,done INTEGER,completed_at TEXT
            );
            INSERT INTO tasks VALUES
                (1,1,'Отчет','2026-12-20','10:00',0,NULL),
                (2,2,'Работа','2026-12-20','10:00',0,NULL);
        """)
    app = build_app(path, lambda: NOW)
    app.change_zone(1, KRS, "instant")
    app = build_app(path, lambda: NOW)
    assert app.tasks(1)[0]["due_time"] == "14:00"
    assert app.tasks(2)[0]["due_time"] == "10:00"


def test_travel_keeps_actual_alert_time_and_updates_message(planner):
    app = planner
    app.save_entry(1, "event", "Планерка", DAY, "11:00")
    app.change_zone(1, KRS, "instant")
    ten_moscow = datetime(2026, 12, 20, 7, tzinfo=timezone.utc)
    alerts = pending(app)
    assert len(alerts) == 2
    assert alerts[-1][0] == ten_moscow.timestamp()
    assert "15:00" in alerts[-1][1]


def test_trip_mixed_origins_and_return(planner, tmp_path):
    app = planner
    for hour in ("10:00", "14:00"):
        app.save_entry(1, "event", "Созвон", DAY, hour, "daily")
    key = app.save_task(1, "Отчет", DAY, "23:00")
    before = [t for t, _ in pending(app)]
    app.change_zone(1, KRS, "instant")
    assert starts(app) == ["14:00", "18:00"]
    assert app.agenda(1, DAY)["tasks"] == []
    assert app.agenda(1, NEXT)["tasks"][0]["due_time"] == "03:00"
    assert [t for t, _ in pending(app)] == before
    assert any("03:00" in text for _, text in pending(app))
    app.save_entry(1, "event", "Врач", DAY, "18:30")
    app.save_task(1, "Новое дело", DAY, "16:00")
    assert starts(app) == ["14:00", "18:00", "18:30"]
    app = build_app(tmp_path / "trip.db", lambda: NOW)
    app.change_zone(1, MSK, "instant")
    assert starts(app) == ["10:00", "14:00", "14:30"]
    assert app.task(1, key)["due_time"] == "23:00"
    assert app.tasks(1)[1]["due_time"] == "12:00"


def test_keep_current_wall_times_after_travel(planner):
    app = planner
    app.save_entry(1, "event", "Ночь", DAY, "23:00", "weekly")
    app.save_task(1, "Отчет", DAY, "23:00")
    app.change_zone(1, KRS, "instant")
    app.change_zone(1, "UTC", "local")
    assert not starts(app)
    assert starts(app, NEXT) == ["03:00"]
    assert starts(app, "2026-12-28") == ["03:00"]
    assert app.agenda(1, NEXT)["tasks"][0]["due_time"] == "03:00"
    assert [t for t, _ in pending(app)] == [
        datetime(2026, 12, d, h, tzinfo=timezone.utc).timestamp()
        for d, h in [(20, 3), (20, 3), (21, 2), (21, 2)]
    ]


def test_exceptions_lesson_and_boundary(planner):
    app = planner
    key = app.save_entry(
        1, "class", "Пара", DAY, "19:30", "weekly", end="21:00"
    )
    app.move(1, key, "2026-12-27", NEXT, "22:30", "one")
    app.cancel(1, key, "2027-01-03", "one")
    app.change_zone(1, KRS, "instant")
    first = app.entries(1, DAY)[0]
    assert (first["start"], first["end"]) == ("23:30", "01:00")
    moved = app.entries(1, "2026-12-22")[0]
    assert moved["original_day"] == "2026-12-27"
    assert moved["start"] == "02:30"
    assert not starts(app, "2027-01-03")
    app.move(1, key, moved["original_day"], NEXT, "16:00", "one")
    app.change_zone(1, MSK, "instant")
    assert starts(app, NEXT) == ["12:00"]


@pytest.mark.parametrize("mode", ["instant", "local"])
def test_date_only_undated_and_finished(planner, mode):
    app = planner
    app.save_task(1, "Дата", DAY)
    app.save_task(1, "Без срока")
    done = app.save_task(1, "Готово", DAY, "23:00")
    app.complete(1, done)
    old = app.tasks(1, done=True)
    app.change_zone(1, KRS, mode)
    assert app.tasks(1, done=True) == old
    assert app.tasks(1)[0]["due_date"] == DAY
    assert app.tasks(1)[1]["due_date"] is None
    assert [t for t, _ in pending(app)] == [
        datetime(2026, 12, d, 2, tzinfo=timezone.utc).timestamp()
        for d in (19, 20)
    ]


def test_sent_alert_does_not_repeat_when_clock_moves_back(tmp_path):
    now = datetime(2026, 12, 19, 0, tzinfo=timezone.utc)
    app = build_app(tmp_path / "sent.db", lambda: now)
    app.set_zone(1, KRS)
    app.save_task(1, "Дело", DAY, "10:00")
    app.save_entry(1, "event", "Созвон", DAY, "10:00")
    app.save_task(1, "Дата", DAY)
    now = now.replace(hour=4)
    with app.db.transaction(write=True) as conn:
        conn.execute(
            "UPDATE reminders SET status='sent' WHERE scheduled_at<=?",
            (now.timestamp(),),
        )
    app.change_zone(1, MSK, "local")
    app.schedule.refill()
    assert len(pending(app)) == 3
    assert all(t > now.timestamp() + 12 * 3600 for t, _ in pending(app))


def test_edit_deadline_matching_old_source_after_trip(planner):
    app = planner
    key = app.save_task(1, "Отчет", DAY, "10:00")
    app.change_zone(1, KRS, "instant")
    app.save_task(1, "Проверка", DAY, "14:00", task_id=key)
    assert app.task(1, key)["due_time"] == "14:00"
    app.save_task(1, "Проверка", DAY, "10:00", task_id=key)
    assert app.task(1, key)["due_time"] == "10:00"
    app.change_zone(1, MSK, "instant")
    assert app.task(1, key)["due_time"] == "06:00"


def test_cancel_tail_compares_moved_slots_in_one_zone(planner):
    app = planner
    key = app.save_entry(1, "event", "Планерка", DAY, "10:00", "weekly")
    app.change_zone(1, KRS, "instant")
    # 13:00 in Krasnoyarsk precedes the 14:00 meeting from Moscow.
    app.move(1, key, "2026-12-27", DAY, "13:00", "one")
    assert starts(app) == ["13:00", "14:00"]
    app.cancel(1, key, DAY, "following")
    assert starts(app) == ["13:00"]
    assert len(pending(app)) == 2


def test_move_future_and_preserve_existing_exceptions(planner):
    app = planner
    key = app.save_entry(1, "event", "Планерка", DAY, "23:00", "daily")
    app.move(1, key, "2026-12-22", "2026-12-23", "18:00", "one")
    app.cancel(1, key, "2026-12-24", "one")
    app.change_zone(1, KRS, "instant")
    app.move(1, key, NEXT, "2026-12-22", "09:00", "following")
    assert starts(app, NEXT) == ["03:00"]
    assert starts(app, "2026-12-22") == ["09:00"]
    assert starts(app, "2026-12-23") == ["22:00"]
    assert not starts(app, "2026-12-25")
    app.change_zone(1, MSK, "instant")
    assert starts(app, "2026-12-22") == ["05:00"]
    assert starts(app, "2026-12-23") == ["18:00"]


def test_midnight_and_rollback_on_failure(planner, monkeypatch):
    app = planner
    app.save_entry(1, "event", "Созвон", DAY, "23:00")
    app.save_task(1, "Срок", DAY, "22:30")
    before = pending(app)

    def fail(*args):
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(app.schedule.queue, "ensure", fail)
    with pytest.raises(RuntimeError):
        app.change_zone(1, KRS, "instant")
    assert app.zone(1) == MSK and pending(app) == before
    assert starts(app) == ["23:00"]
    assert app.tasks(1)[0]["due_time"] == "22:30"


def test_fall_back_second_hour_keeps_correct_countdown(tmp_path):
    from zoneinfo import ZoneInfo

    from bot.telegram.views import remaining

    now = datetime(2026, 10, 25, 0, 0, tzinfo=timezone.utc)
    app = build_app(tmp_path / "fold.db", lambda: now)
    app.set_zone(1, "UTC")
    key = app.save_task(1, "Встреча", "2026-10-25", "01:30")
    app.change_zone(1, "Europe/Berlin", "instant")
    task = app.task(1, key)
    assert task["due_time"] == "02:30"
    local_now = now.astimezone(ZoneInfo("Europe/Berlin"))
    assert remaining(task, local_now) == "1 ч 30 мин"


def test_dst_is_evaluated_on_each_occurrence(planner):
    app = planner
    app.save_entry(1, "event", "Встреча", "2027-03-21", "10:00", "weekly")
    app.change_zone(1, "Europe/Berlin", "instant")
    assert starts(app, "2027-03-21") == ["08:00"]
    assert starts(app, "2027-03-28") == ["09:00"]
    app.change_zone(1, KRS, "local")
    assert starts(app, "2027-03-21") == ["08:00"]
    assert starts(app, "2027-03-28") == ["09:00"]
