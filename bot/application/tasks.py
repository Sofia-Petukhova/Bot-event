from __future__ import annotations

from bot.reminders import notice_times
from bot.tasks import urgency
from bot.zones import at, convert


def display_task(row, tz):
    if row["done"]:
        return row
    day, clock = convert(row["due_date"], row["due_time"], row["timezone"], tz)
    visible = dict(row, due_date=day, due_time=clock)
    if clock and row["timezone"] and row["timezone"] != tz:
        visible["deadline"] = at(
            row["due_date"], row["due_time"], row["timezone"]
        )
    return visible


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
            original_zone = tz
            same_deadline = False
            if previous:
                visible = display_task(previous, tz)
                if (due_date, due_time) == (
                    visible["due_date"],
                    visible["due_time"],
                ):
                    same_deadline = True
                    original_zone = previous["timezone"] or tz
                    due_date, due_time = (
                        previous["due_date"],
                        previous["due_time"],
                    )
            key = self.records.save(
                conn,
                owner,
                title,
                due_date,
                due_time,
                task_id,
                tz=original_zone,
            )
            task = self.records.get_task(conn, owner, key)
            day, time = task["due_date"], task["due_time"]
            text = self._notice_text(display_task(task, tz))
            if same_deadline:
                self.queue.update_text(conn, owner, "task", str(key), text)
                return key
            times = notice_times(day, time, tz, self.clock())
            self.queue.replace(
                conn, owner, "task", str(key), [(t, text) for t in times]
            )
            return key

    @staticmethod
    def _notice_text(task):
        text = f"Дело: {task['title']}"
        if not task["due_date"]:
            return text
        time = task["due_time"] or "до конца дня"
        return f"{text}\nСрок: {task['due_date']} {time}"

    def refill(self, conn, owner, tz, now):
        for task in self.records.list_tasks(conn, owner, done=False):
            origin = (task["timezone"] or tz) if task["due_time"] else tz
            times = notice_times(
                task["due_date"], task["due_time"], origin, now
            )
            text = self._notice_text(display_task(task, tz))
            self.queue.update_text(conn, owner, "task", str(task["id"]), text)
            self.queue.ensure(
                conn,
                owner,
                "task",
                str(task["id"]),
                [(at, text) for at in times],
            )

    def complete(self, owner: int, task_id: int) -> bool:
        with self.db.transaction(write=True) as conn:
            row = self.records.get_task(conn, owner, task_id)
            if row and not row["done"] and row["due_time"]:
                tz = self.profiles.zone(conn, owner)
                visible = display_task(row, tz)
                self.records.save(
                    conn,
                    owner,
                    row["title"],
                    visible["due_date"],
                    visible["due_time"],
                    task_id,
                    tz=tz,
                )
            if not self.records.complete(conn, owner, task_id, self.clock()):
                return False
            self.queue.replace(conn, owner, "task", str(task_id), [])
            return True

    def _annotate(self, conn, owner: int, rows) -> list[dict]:
        tz = self.profiles.zone(conn, owner)
        now = self.clock()
        return [
            dict(
                display_task(row, tz),
                urgency="none"
                if row["done"]
                else urgency(
                    row["due_date"],
                    row["due_time"],
                    (row["timezone"] or tz) if row["due_time"] else tz,
                    now,
                ),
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
