"""Public use cases. Concrete persistence adapters are supplied at startup."""

from zoneinfo import ZoneInfo

from .schedule import ScheduleCommands
from .tasks import TaskCommands


class App:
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
        self.save_task = self.task_commands.save_task
        self.complete = self.task_commands.complete
        self.tasks = self.task_commands.tasks
        self.save_entry = self.schedule.save_entry
        self.entries = self.schedule.entries
        self.move = self.schedule.move
        self.cancel = self.schedule.cancel
        self.edit_entry = self.schedule.edit_entry

    def zone(self, owner):
        with self.db.transaction() as conn:
            return self.profiles.zone(conn, owner)

    def set_zone(self, owner, tz):
        ZoneInfo(tz)
        with self.db.transaction(write=True) as conn:
            existing = self.profiles.zone(conn, owner)
            if existing is not None and existing != tz:
                raise ValueError("Часовой пояс уже выбран.")
            self.profiles.set_zone(conn, owner, tz)

    def agenda(self, owner, day, today=False):
        with self.db.transaction() as conn:
            tz = self.profiles.zone(conn, owner)
            now = self.clock()
            opened = self.task_commands.read(conn, owner, False, tz, now)
            completed = self.task_commands.read(conn, owner, True, tz, now)
            overdue = [r for r in opened if today and r["urgency"] == "overdue"]
            due = [
                r
                for r in opened + completed
                if r["due_date"] == day and r not in overdue
            ]
            return {
                "entries": self.schedule.records.entries(conn, owner, day),
                "tasks": due,
                "overdue": overdue,
            }
