from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from bot.reminders import notice_times


def event_text(item: dict, day: str, start: str) -> str:
    text = f"Мероприятие: {item['title']}\n{day} в {start}"
    if item.get("place"):
        text += f"\nМесто: {item['place']}"
    return text


def fill_events(
    conn,
    owner: int,
    tz: str,
    now: datetime,
    schedule,
    queue,
    series: set[int] | None = None,
) -> None:
    """Cover both notification intervals in local time."""
    today = now.astimezone(ZoneInfo(tz)).date()
    end = today + timedelta(days=3)
    for item in schedule.entries_between(
        conn, owner, today.isoformat(), end.isoformat(), tz, planning=True
    ):
        day = item["day"]
        if item["kind"] != "event" or (
            series is not None and item["id"] not in series
        ):
            continue
        moment = item["_moment"]
        times = notice_times(
            moment.date().isoformat(),
            moment.time().isoformat(),
            moment.tzinfo.key,
            now,
        )
        # Keep due messages and retries intact during a refill.
        text = event_text(item, day, item["start"])
        key = f"{item['id']}:{item['original_day']}"
        queue.ensure(conn, owner, "event", key, [(at, text) for at in times])
