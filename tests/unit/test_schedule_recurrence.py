from datetime import date

from bot.schedule import occurrence_days


def test_biweekly_period_is_anchored_at_first_day_and_includes_last_day():
    assert list(
        occurrence_days(
            date(2026, 1, 3),
            "biweekly",
            date(2026, 2, 14),
            date(2026, 1, 10),
            date(2026, 2, 28),
        )
    ) == [date(2026, 1, 17), date(2026, 1, 31), date(2026, 2, 14)]


def test_unbounded_daily_period_can_reach_end_of_date_range():
    assert list(
        occurrence_days(
            date(2026, 1, 3), "daily", None, date(9999, 12, 30), date.max
        )
    ) == [date(9999, 12, 30), date.max]
