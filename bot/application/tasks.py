from bot.reminders import notice_times
from bot.tasks import urgency


class TaskCommands:
    def __init__(self, database, records, queue, profiles, clock):
        self.db = database
        self.records = records
        self.queue = queue
        self.profiles = profiles
        self.clock = clock

    def save_task(self, owner, title, due_date=None, due_time=None, task_id=None):
        with self.db.transaction(write=True) as conn:
            tz = self.profiles.zone(conn, owner)
            if tz is None:
                raise ValueError("Сначала выберите часовой пояс.")
            key = self.records.save(conn, owner, title, due_date, due_time, task_id)
            times = (
                notice_times(due_date, due_time, tz, self.clock()) if due_date else []
            )
            text = f"Дело: {title}\nСрок: {due_date} {due_time or ''}".strip()
            self.queue.replace(
                conn, owner, "task", str(key), [(t, text) for t in times]
            )
            return key

    def complete(self, owner, task_id):
        with self.db.transaction(write=True) as conn:
            self.records.complete(conn, owner, task_id)
            self.queue.replace(conn, owner, "task", str(task_id), [])

    def read(self, conn, owner, done, tz, now):
        rows = self.records.list_tasks(conn, owner, done)
        return [
            dict(
                row,
                urgency="none"
                if done
                else urgency(row["due_date"], row["due_time"], tz, now),
            )
            for row in rows
        ]

    def tasks(self, owner, done=False):
        with self.db.transaction() as conn:
            return self.read(
                conn, owner, done, self.profiles.zone(conn, owner), self.clock()
            )
