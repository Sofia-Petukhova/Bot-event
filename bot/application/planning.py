from datetime import timedelta
from zoneinfo import ZoneInfo

from bot.reminders import notice_times


def fill_events(conn, owner, tz, now, schedule, queue, series=None):
    """Maintain enough local dates to cover both notification intervals."""
    today = now.astimezone(ZoneInfo(tz)).date()
    end = today + timedelta(days=3)
    for item in schedule.entries_between(
        conn, owner, today.isoformat(), end.isoformat()
    ):
        day = item["day"]
        if item["kind"] != "event" or (series is not None and item["id"] not in series):
            continue
        times = notice_times(day, item["start"], tz, now)
        # During a rolling refill the worker may still have a due message
        # awaiting delivery. Upserts only add future notice times.
        text = f"Мероприятие: {item['title']}\n{day} в {item['start']}"
        if item.get("place"):
            text += f"\nМесто: {item['place']}"
        key = f"{item['id']}:{item['original_day']}"
        queue.ensure(conn, owner, "event", key, [(at, text) for at in times])
