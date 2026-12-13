import calendar
from datetime import date

from .views import inline

MONTHS = (
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)


def parse_day(value: str) -> date:
    try:
        day = date.fromisoformat(value)
        if day.isoformat() == value:
            return day
    except ValueError:
        pass
    raise ValueError("Введите существующую дату в формате ГГГГ-ММ-ДД.")


def month_picker(month, token):
    month = month.replace(day=1)

    def month_button(label, year, number):
        return (label, f"f:{token}:month:{year:04d}-{number:02d}-01")

    rows = [
        [
            (label, "noop")
            for label in ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
        ]
    ]
    weeks = calendar.Calendar().monthdayscalendar(month.year, month.month)
    for week in weeks:
        rows.append(
            [
                (
                    str(day),
                    f"f:{token}:day:{month.replace(day=day).isoformat()}",
                )
                if day
                else ("·", "noop")
                for day in week
            ]
        )

    navigation = []
    if month != date.min:
        year, offset = divmod(month.year * 12 + month.month - 2, 12)
        navigation.append(month_button("‹ Месяц", year, offset + 1))
    if month != date(9999, 12, 1):
        year, offset = divmod(month.year * 12 + month.month, 12)
        navigation.append(month_button("Месяц ›", year, offset + 1))
    if navigation:
        rows.append(navigation)
    rows.append([("Закрыть", f"f:{token}:close")])
    return f"{MONTHS[month.month - 1]} {month.year}", inline(rows)
