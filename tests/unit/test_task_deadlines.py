from datetime import datetime, timezone

import pytest

from bot.reminders import notice_times
from bot.tasks import urgency


@pytest.mark.parametrize(
    ("day", "time", "now", "expected"),
    [
        (None, None, "2026-11-20T17:00:00+00:00", "none"),
        ("2026-11-27", None, "2026-11-20T16:59:59+00:00", "later"),
        ("2026-11-27", None, "2026-11-20T17:00:00+00:00", "soon"),
        ("2026-11-27", None, "2026-11-20T17:00:01+00:00", "soon"),
        ("2026-11-27", None, "2026-11-26T17:00:00+00:00", "soon"),
        ("2026-11-27", None, "2026-11-26T17:00:01+00:00", "urgent"),
        ("2026-11-27", None, "2026-11-27T16:59:59+00:00", "urgent"),
        ("2026-11-27", None, "2026-11-27T17:00:00+00:00", "overdue"),
        ("2026-11-27", "12:00", "2026-11-27T05:00:00+00:00", "overdue"),
    ],
)
def test_urgency_at_deadline_boundaries(day, time, now, expected):
    assert (
        urgency(day, time, "Asia/Krasnoyarsk", datetime.fromisoformat(now))
        == expected
    )


@pytest.mark.parametrize(
    ("day", "time", "tz", "now", "expected"),
    [
        (
            "0001-01-01",
            "00:00",
            "Etc/GMT-14",
            "0001-01-01T00:00:00+00:00",
            "overdue",
        ),
        (
            "9999-12-31",
            "19:30",
            "Etc/GMT+5",
            "9999-12-31T23:30:00+00:00",
            "urgent",
        ),
        (
            "9999-12-31",
            None,
            "Etc/GMT-14",
            "9999-12-31T09:59:59+00:00",
            "urgent",
        ),
        (
            "9999-12-31",
            None,
            "Etc/GMT-14",
            "9999-12-31T10:00:00+00:00",
            "overdue",
        ),
        (
            "9999-12-31",
            None,
            "Etc/GMT+5",
            "9999-12-31T23:59:59+00:00",
            "urgent",
        ),
    ],
)
def test_urgency_at_first_and_last_iso_dates(day, time, tz, now, expected):
    assert urgency(day, time, tz, datetime.fromisoformat(now)) == expected


@pytest.mark.parametrize(
    ("day", "time", "tz", "now", "expected"),
    [
        (None, None, "Asia/Krasnoyarsk", "2026-11-20T00:00:00+00:00", []),
        (
            "2026-11-27",
            None,
            "Asia/Krasnoyarsk",
            "2026-11-25T00:00:00+00:00",
            ["2026-11-26T02:00:00+00:00", "2026-11-27T02:00:00+00:00"],
        ),
        (
            "2026-11-27",
            "16:00",
            "Asia/Krasnoyarsk",
            "2026-11-27T07:30:00+00:00",
            ["2026-11-27T08:00:00+00:00"],
        ),
        (
            "2026-11-27",
            "16:00",
            "Asia/Krasnoyarsk",
            "2026-11-27T08:00:00+00:00",
            [],
        ),
        (
            "2026-03-29",
            "10:00",
            "Europe/Berlin",
            "2026-03-27T00:00:00+00:00",
            ["2026-03-28T08:00:00+00:00", "2026-03-29T07:00:00+00:00"],
        ),
        (
            "0001-01-01",
            None,
            "UTC",
            "0001-01-01T00:00:00+00:00",
            ["0001-01-01T09:00:00+00:00"],
        ),
        ("0001-01-01", None, "Etc/GMT-14", "0001-01-01T00:00:00+00:00", []),
        (
            "0001-01-01",
            "00:30",
            "Etc/GMT+5",
            "0001-01-01T00:00:00+00:00",
            ["0001-01-01T04:30:00+00:00"],
        ),
        (
            "9999-12-31",
            "19:30",
            "Etc/GMT+5",
            "9999-12-30T00:00:00+00:00",
            ["9999-12-31T00:30:00+00:00", "9999-12-31T23:30:00+00:00"],
        ),
        (
            "9999-12-31",
            "23:00",
            "Etc/GMT+5",
            "9999-12-30T00:00:00+00:00",
            ["9999-12-31T04:00:00+00:00"],
        ),
        (
            "2026-03-29",
            None,
            "Europe/Berlin",
            "2026-03-27T00:00:00+00:00",
            ["2026-03-28T08:00:00+00:00", "2026-03-29T07:00:00+00:00"],
        ),
    ],
)
def test_notice_times_use_the_deadline_strategy(day, time, tz, now, expected):
    actual = notice_times(day, time, tz, datetime.fromisoformat(now))
    assert [moment.isoformat() for moment in actual] == expected
    assert all(moment.tzinfo == timezone.utc for moment in actual)


def test_remaining_across_spring_clock_change():
    from zoneinfo import ZoneInfo

    from bot.telegram.views import remaining

    berlin = ZoneInfo("Europe/Berlin")
    now = datetime(2026, 3, 29, 1, 30, tzinfo=berlin)
    task = {"due_date": "2026-03-29", "due_time": "03:30"}
    assert remaining(task, now) == "1 ч"
