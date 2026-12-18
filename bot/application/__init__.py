"""Application facade for tasks, profiles and scheduling."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from .schedule import ScheduleCommands
from .tasks import TaskCommands
from .zone_change import STRATEGIES, apply_change


class App:
    """Expose the planner operations used by Telegram."""

    def __init__(
        self, database, profiles, task_records, schedule_records, queue, clock
    ):
        self.db = database
        self.profiles = profiles
        self.clock = clock
        self.task_commands = TaskCommands(
            database, task_records, queue, profiles, clock
        )
        self.schedule = ScheduleCommands(
            database, schedule_records, queue, profiles, clock
        )

    def save_task(
        self,
        owner: int,
        title: str,
        due_date: str | None = None,
        due_time: str | None = None,
        task_id: int | None = None,
    ) -> int:
        return self.task_commands.save_task(
            owner, title, due_date, due_time, task_id
        )

    def complete(self, owner: int, task_id: int) -> bool:
        return self.task_commands.complete(owner, task_id)

    def task(
        self, owner: int, task_id: int, done: bool = False
    ) -> dict | None:
        return self.task_commands.task(owner, task_id, done)

    def tasks(self, owner: int, done: bool = False) -> list[dict]:
        return self.task_commands.tasks(owner, done)

    def save_entry(
        self,
        owner: int,
        kind: str,
        title: str,
        day: str,
        start: str,
        period: str = "once",
        until: str | None = None,
        **details: str | None,
    ) -> int:
        return self.schedule.save_entry(
            owner,
            kind=kind,
            title=title,
            day=day,
            start=start,
            period=period,
            until=until,
            **details,
        )

    def entries(self, owner: int, day: str) -> list[dict]:
        return self.schedule.entries(owner, day)

    def move(
        self,
        owner: int,
        entry_id: int,
        original_day: str,
        new_day: str,
        new_start: str,
        scope: str,
    ) -> None:
        self.schedule.move(
            owner, entry_id, original_day, new_day, new_start, scope
        )

    def cancel(
        self, owner: int, entry_id: int, original_day: str, scope: str
    ) -> None:
        self.schedule.cancel(owner, entry_id, original_day, scope)

    def edit_entry(
        self,
        owner: int,
        entry_id: int,
        fields: dict,
        *,
        original_day: str | None = None,
    ) -> None:
        self.schedule.edit_entry(
            owner, entry_id, fields, original_day=original_day
        )

    def zone(self, owner: int) -> str | None:
        with self.db.transaction() as conn:
            return self.profiles.zone(conn, owner)

    def set_zone(self, owner: int, tz: str) -> None:
        ZoneInfo(tz)
        with self.db.transaction(write=True) as conn:
            existing = self.profiles.zone(conn, owner)
            if existing is not None and existing != tz:
                raise ValueError("Часовой пояс уже выбран.")
            self.profiles.set_zone(conn, owner, tz)

    def zone_counts(self, owner: int) -> dict[str, int]:
        with self.db.transaction() as conn:
            counts = self.schedule.records.counts(conn, owner)
            tasks = self.task_commands.records.list_tasks(conn, owner, False)
            counts["task"] = sum(bool(t["due_date"]) for t in tasks)
            return counts

    def change_zone(self, owner: int, tz: str, mode: str = "local") -> None:
        """Replan future reminders only after explicit confirmation."""
        ZoneInfo(tz)
        if mode not in STRATEGIES:
            raise ValueError(
                "Выберите, перевести время записей или оставить его как есть."
            )
        with self.db.transaction(write=True) as conn:
            old = self.profiles.zone(conn, owner)
            if old == tz:
                return
            apply_change(conn, self, owner, old, tz, STRATEGIES[mode])

    def agenda(self, owner: int, day: str, today: bool = False) -> dict:
        with self.db.transaction() as conn:
            due, overdue = self.task_commands.for_day(conn, owner, day, today)
            return {
                "entries": self.schedule.records.entries(
                    conn, owner, day, self.profiles.zone(conn, owner)
                ),
                "tasks": due,
                "overdue": overdue,
            }
