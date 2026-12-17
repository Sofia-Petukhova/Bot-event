"""Strategies for changing a planner's display zone."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Protocol

from bot.reminders import notice_times

from .planning import event_text, fill_events


class ZoneChangeStrategy(Protocol):
    def apply(self, conn, app, owner, old, new, now) -> None: ...


class PreserveInstantStrategy:
    """Travel: retain each occurrence's source and UTC delivery time."""

    def apply(self, conn, app, owner, old, new, now):
        # Date-only alerts stay at local 09:00.
        app.schedule.queue.clear_date_only(conn, owner, now)


class PreserveLocalTimeStrategy:
    """Keep the displayed dates and times in the new zone."""

    def apply(self, conn, app, owner, old, new, now):
        app.task_commands.records.rebase(conn, owner, old, new)
        app.schedule.records.rebase(conn, owner, old, new)
        app.schedule.queue.clear_future(conn, owner, now)


STRATEGIES: dict[str, ZoneChangeStrategy] = {
    "instant": PreserveInstantStrategy(),
    "local": PreserveLocalTimeStrategy(),
}


def _slots(conn, app, owner, zone, kind, key):
    """Return both leads in order, even when one has already passed."""
    earliest = datetime.min.replace(tzinfo=timezone.utc)
    if kind == "task":
        task = app.task_commands.records.get_task(conn, owner, int(key))
        if not task or task["done"]:
            return []
        if task["due_time"]:
            zone = task["timezone"] or zone
        return notice_times(task["due_date"], task["due_time"], zone, earliest)
    entry, day = key.split(":", 1)
    try:
        item = app.schedule.records.occurrence(
            conn, owner, int(entry), day, zone, planning=True
        )
    except LookupError:
        return []
    moment = item["_moment"]
    return notice_times(
        moment.date().isoformat(),
        moment.time().isoformat(),
        moment.tzinfo.key,
        earliest,
    )


def _handled(conn, app, owner, zone, now):
    # A time zone correction can shift a notice by at most 26 hours.
    recent = app.schedule.queue.delivery_history(
        conn, owner, now - timedelta(days=2), now
    )
    for kind, key, stamp in recent:
        for i, at in enumerate(_slots(conn, app, owner, zone, kind, key)):
            if at.timestamp() == stamp:
                yield kind, key, i


def apply_change(conn, app, owner, old, new, strategy: ZoneChangeStrategy):
    now = app.clock()
    schedule = app.schedule.records
    queue = app.schedule.queue
    handled = list(_handled(conn, app, owner, old, now))
    strategy.apply(conn, app, owner, old, new, now)
    app.profiles.set_zone(conn, owner, new)
    for kind, key, index in handled:
        times = _slots(conn, app, owner, new, kind, key)
        if index < len(times) and times[index] > now:
            queue.cover(conn, owner, kind, key, times[index])
    app.task_commands.refill(conn, owner, new, now)
    for entry, day in queue.pending_events(conn, owner):
        slot = schedule.occurrence(conn, owner, int(entry), day, new)
        queue.update_text(
            conn,
            owner,
            "event",
            f"{entry}:{day}",
            event_text(slot, slot["day"], slot["start"]),
        )
    fill_events(conn, owner, new, now, schedule, queue)
