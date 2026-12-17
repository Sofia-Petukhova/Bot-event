from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from bot.application import App
from bot.clock import utc_now
from bot.db import profiles, reminders, schedule, tasks
from bot.db.database import Database
from bot.db.migrations import backfill_zones


def build_app(
    path: str | Path, clock: Callable[[], datetime] | None = None
) -> App:
    database = Database(path)
    with database.transaction(write=True) as conn:
        for module in (profiles, tasks, schedule, reminders):
            module.init(conn)
        backfill_zones(conn)
    return App(
        database,
        profiles,
        tasks,
        schedule,
        reminders,
        clock or utc_now,
    )
