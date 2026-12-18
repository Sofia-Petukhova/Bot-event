"""Preview and confirm a profile zone change."""

from datetime import datetime, time, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

from . import forms
from .views import MAIN_MENU_LABEL, inline

OPTIONS = {
    "instant": "✈️ Я в поездке",
    "local": "🕐 Я ошибся с часовым поясом",
}


def difference(minutes):
    if not minutes:
        return "время совпадает"
    sign = "+" if minutes >= 0 else "-"
    hours, rest = divmod(abs(minutes), 60)
    if rest:
        prefix = f"{hours} ч " if hours else ""
        return f"{sign}{prefix}{rest} мин"
    unit = "часов"
    if not 11 <= hours <= 14:
        if hours % 10 == 1:
            unit = "час"
        elif 2 <= hours % 10 <= 4:
            unit = "часа"
    return f"{sign}{hours} {unit}"


def reminder_example(meeting):
    utc = meeting.astimezone(timezone.utc) - timedelta(hours=1)
    notice = utc.astimezone(meeting.tzinfo)
    when = "накануне " if notice.date() < meeting.date() else ""
    return f"Напоминание за час придет {when}в {notice:%H:%M}."


def preview(old, new, now, labels):
    source, target = ZoneInfo(old), ZoneInfo(new)
    today = now.astimezone(source).date()
    before = datetime.combine(today, time(10), source)
    after = before.astimezone(target)
    local = datetime.combine(today, time(10), target)
    shift = int((after.utcoffset() - before.utcoffset()).total_seconds() / 60)
    when = {1: " на следующий день", -1: " накануне"}.get(
        (after.date() - today).days, ""
    )
    route = f"{labels.get(old, old)} → {labels.get(new, new)}"
    return (
        f"🌍 <b>{escape(route)} ({difference(shift)})</b>\n\n"
        "Вы меняете часовой пояс. Что сделать с уже запланированными "
        "делами, парами и мероприятиями?\n\n"
        f"<b>{OPTIONS['instant']}</b>\n"
        "Переведу время записей на местное. Если встреча была назначена "
        f"на 10:00, она будет в {after:%H:%M}{when}. "
        f"{reminder_example(after)}\n\n"
        f"<b>{OPTIONS['local']}</b>\n"
        "Оставлю время записей без изменений. Встреча на 10:00 останется "
        f"в 10:00 по местному времени. {reminder_example(local)}\n\n"
        "В каждом случае новые записи будут создаваться по местному "
        "времени.\n\n"
        "У дел без точного времени дата не изменится. Напомню о них "
        "накануне и в указанный день в 09:00 по местному времени."
    )


def cancel_label(draft):
    return "Отмена" if draft.get("onboarding") else MAIN_MENU_LABEL


async def choose_strategy(message, state, draft):
    await forms.store_phase(state, draft, "zone_method")
    rows = [
        [forms.flow_button(draft, label, "method:" + key)]
        for key, label in OPTIONS.items()
    ]
    rows.append([forms.flow_button(draft, cancel_label(draft), "cancel")])
    await message.answer(
        draft["preview"], parse_mode="HTML", reply_markup=inline(rows)
    )


async def confirm_strategy(message, state, draft, mode):
    draft["method"] = mode
    await forms.store_phase(state, draft, "zone_confirm")
    counts = draft["counts"]
    explanation = (
        "Время в расписании и делах будет показано по новому часовому поясу. "
        "Некоторые записи могут перейти на другой день."
        if mode == "instant"
        else "Даты и время останутся прежними. Встреча в 10:00 "
        "будет в 10:00 по новому часовому поясу."
    )
    repeat_note = ""
    if counts["class"] or counts["event"]:
        repeat_note = (
            "Если пара или мероприятие повторяется, время изменится "
            "сразу для всех повторений.\n\n"
            if mode == "instant"
            else "Если пара или мероприятие повторяется, время останется "
            "прежним для всех повторений.\n\n"
        )
    text = (
        f"Подтвердите изменения\n{draft['route']}\n\n"
        f"{OPTIONS[mode]}\n{explanation}\n\n"
        f"Пары - {counts['class']}\n"
        f"Мероприятия - {counts['event']}\n"
        f"Открытые дела со сроком - {counts['task']}\n\n"
        f"{repeat_note}"
        "После подтверждения я обновлю напоминания."
    )
    buttons = [
        ("Подтвердить", "confirm"),
        ("Назад", "back"),
        (cancel_label(draft), "cancel"),
    ]
    rows = [
        [forms.flow_button(draft, label, action)] for label, action in buttons
    ]
    await message.answer(text, reply_markup=inline(rows))
