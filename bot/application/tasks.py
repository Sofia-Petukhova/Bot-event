from __future__ import annotations

from bot.reminders import notice_times
from bot.tasks import urgency


class TaskCommands:
    def __init__(self, database, records, queue, profiles, clock):
        self.db = database
        self.records = records
        self.queue = queue
        self.profiles = profiles
        self.clock = clock

    def save_task(
        self,
        owner: int,
        title: str,
        due_date: str | None = None,
        due_time: str | None = None,
        task_id: int | None = None,
    ) -> int:
        with self.db.transaction(write=True) as conn:
            tz = self.profiles.zone(conn, owner)
            if tz is None:
                raise ValueError("Сначала выберите часовой пояс.")
            previous = None
            if task_id is not None:
                previous = self.records.get_task(conn, owner, task_id)
            key = self.records.save(
                conn, owner, title, due_date, due_time, task_id
            )
            task = self.records.get_task(conn, owner, key)
            day, time = task["due_date"], task["due_time"]
            text = f"Дело: {task['title']}\nСрок: {day} {time or ''}".strip()
            if previous and (previous["due_date"], previous["due_time"]) == (
                day,
                time,
            ):
                self.queue.update_text(conn, owner, "task", str(key), text)
                return key
            times = notice_times(day, time, tz, self.clock())
            self.queue.replace(
                conn, owner, "task", str(key), [(t, text) for t in times]
            )
            return key

    def complete(self, owner: int, task_id: int) -> bool:
        with self.db.transaction(write=True) as conn:
            if not self.records.complete(conn, owner, task_id, self.clock()):
                return False
            self.queue.replace(conn, owner, "task", str(task_id), [])
            return True

    def _annotate(self, conn, owner: int, rows) -> list[dict]:
        tz = self.profiles.zone(conn, owner)
        now = self.clock()
        return [
            dict(
                row,
                urgency="none"
                if row["done"]
                else urgency(row["due_date"], row["due_time"], tz, now),
            )
            for row in rows
        ]

    def task(self, owner: int, task_id: int, done: bool) -> dict | None:
        with self.db.transaction() as conn:
            row = self.records.get_task(conn, owner, task_id)
            if row is None or row["done"] != done:
                return None
            return self._annotate(conn, owner, [row])[0]

    def tasks(self, owner: int, done: bool = False) -> list[dict]:
        with self.db.transaction() as conn:
            rows = self.records.list_tasks(conn, owner, done)
            return self._annotate(conn, owner, rows)

    def for_day(
        self, conn, owner: int, day: str, today: bool
    ) -> tuple[list[dict], list[dict]]:
        rows = self.records.for_day(conn, owner, day, today)
        due, overdue = [], []
        for task in self._annotate(conn, owner, rows):
            if today and task["urgency"] == "overdue":
                overdue.append(task)
            elif task["due_date"] == day:
                due.append(task)
        return due, overdue
