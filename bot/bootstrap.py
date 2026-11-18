from datetime import datetime, timezone

from bot.application import App
from bot.db import profiles, reminders, schedule, tasks
from bot.db.database import Database


def build_app(path, clock=None):
    database = Database(path)
    with database.transaction(write=True) as conn:
        for module in (profiles, tasks, schedule, reminders):
            module.init(conn)
    return App(
        database,
        profiles,
        tasks,
        schedule,
        reminders,
        clock or (lambda: datetime.now(timezone.utc)),
    )
