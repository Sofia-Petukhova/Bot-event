"""Preview and confirm a profile zone change."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

from . import forms
from .views import MAIN_MENU_LABEL, inline

OPTIONS = {
    "instant": "✈️ Перевести время записей",
    "local": "🕐 Оставить время без изменений",
}


def difference(minutes):
    sign = "+" if minutes >= 0 else "−"
    hours, rest = divmod(abs(minutes), 60)
    return f"{sign}{hours:02}:{rest:02}"


def preview(old, new, now, labels):
    source, target = ZoneInfo(old), ZoneInfo(new)
    today = now.astimezone(source).date()
    before = datetime.combine(today, time(10), source)
    after = before.astimezone(target)
    shift = int((after.utcoffset() - before.utcoffset()).total_seconds() / 60)
    when = {1: " завтра", -1: " вчера", -2: " позавчера"}.get(
        (after.date() - today).days, ""
    )
    route = f"{labels.get(old, old)} → {labels.get(new, new)}"
    return (
        f"{route}\nРазница сегодня {difference(shift)}\n\n"
        "Как поступить с записями?\n\n"
        "✈️ Если вы в поездке, переведите время. Созвон состоится "
        "в тот же момент.\n"
        f"Сегодня в 10:00 → {after:%H:%M}{when}.\n\n"
        "🕐 Если ошиблись с поясом, сохраните даты и часы.\n"
        "Сегодня в 10:00 → 10:00.\n\n"
        "Дела без точного времени сохранят свои даты. "
        "Новые записи будут создаваться по новому местному времени."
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
    await message.answer(draft["preview"], reply_markup=inline(rows))


async def confirm_strategy(message, state, draft, mode):
    draft["method"] = mode
    await forms.store_phase(state, draft, "zone_confirm")
    counts = draft["counts"]
    explanation = (
        "Время изменится с учётом разницы поясов на дату каждой записи."
        if mode == "instant"
        else "Даты и часы останутся прежними по новому местному времени."
    )
    text = (
        f"Подтвердите изменения\n{draft['route']}\n\n"
        f"{OPTIONS[mode]}\n{explanation}\n\n"
        f"Занятия — {counts['class']}\n"
        f"Мероприятия — {counts['event']}\n"
        f"Дела — {counts['task']}\n\n"
        "Каждая часть серии учтена один раз. "
        "Бот обновит будущие напоминания."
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
