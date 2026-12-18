from datetime import timezone

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot.tasks import time_until_deadline

PERIODS = {
    "once": "Один раз",
    "daily": "Каждый день",
    "weekly": "Каждую неделю",
    "biweekly": "Раз в две недели",
}

PLAN_BUTTON = "Запланировать"
CLASSES_BUTTON = "Расписание пар"
TIMEZONE_BUTTON = "Часовой пояс"
RESTART_BUTTON = "Начать заново"
MAIN_MENU_LABEL = "Главное меню"
MAIN_MENU_BUTTON = (MAIN_MENU_LABEL, "menu")
DEADLINE_MARKERS = {"later": "🟢", "soon": "🟡", "urgent": "🟠"}
MAIN_BUTTONS = (
    ("Сегодня", PLAN_BUTTON),
    (CLASSES_BUTTON, "Дела"),
    ("Мероприятия", TIMEZONE_BUTTON),
    (RESTART_BUTTON,),
)
ENTRY_LABELS = {"class": "Пара", "event": "Мероприятие"}
ADD_BUTTONS = {
    "task": "Добавить дело",
    "class": "Добавить пару",
    "event": "Добавить мероприятие",
}
SECTION_LABELS = {"class": CLASSES_BUTTON, "event": "Мероприятия"}
FIELD_LABELS = {
    "title": "Название",
    "due_date": "Дата",
    "due_time": "Время",
    "day": "Дата",
    "start": "Время начала",
    "end": "Время окончания",
    "period": "Повторение",
    "until": "Повторять до",
    "room": "Аудитория",
    "teacher": "Преподаватель",
    "lesson_type": "Тип занятия",
    "place": "Место",
    "note": "Заметка",
    "new_day": "Новая дата",
    "new_start": "Новое время начала",
}


def inline(rows):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=text, callback_data=data)
                for text, data in row
            ]
            for row in rows
            if row
        ]
    )


def main_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=text) for text in row] for row in MAIN_BUTTONS
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def remaining(task, local_now):
    if task.get("deadline") is not None:
        delta = task["deadline"] - local_now.astimezone(timezone.utc)
    else:
        delta = time_until_deadline(
            task["due_date"], task["due_time"], local_now.tzinfo, local_now
        )
    minutes = max(0, int(delta.total_seconds() // 60))
    if minutes == 0:
        return "меньше минуты"
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)
    return " ".join(
        f"{amount} {unit}"
        for amount, unit in ((days, "дн."), (hours, "ч"), (minutes, "мин"))
        if amount
    )


def task_caption(task, local_now):
    line = task["title"]
    if task["due_date"]:
        deadline = f"{task['due_date']} {task['due_time'] or 'до конца дня'}"
        line += f" · {deadline}"
    if task["done"]:
        return f"✅ {line} · Выполнено"
    if not task["due_date"]:
        return f"⚪ {line} · Без срока"
    if task["urgency"] == "overdue":
        return f"🔴 {line} · Просрочено"
    marker = DEADLINE_MARKERS[task["urgency"]]
    return f"{marker} {line} · Осталось {remaining(task, local_now)}"


def task_items(tasks, local_now):
    return [
        (
            task_caption(task, local_now),
            (
                button_text(task["title"]),
                f"task:{task['id']}:{int(task['done'])}",
            ),
        )
        for task in tasks
    ]


def entry_key(entry):
    return f"{entry['id']}:{entry['day']}:{entry['original_day']}"


def entry_title(entry):
    title = entry["title"]
    if entry.get("lesson_type"):
        title += f" · {entry['lesson_type']}"
    return title


def entry_caption(entry):
    interval = entry["start"]
    if entry.get("end"):
        interval += f"-{entry['end']}"
        if entry.get("end_day") and entry["end_day"] != entry["day"]:
            interval += f" ({entry['end_day']})"
    return f"{interval} · {entry_title(entry)}"


def entry_card(entry):
    kind = entry["kind"]
    lines = [
        ENTRY_LABELS[kind],
        entry_caption(entry),
        f"Дата: {entry['day']}",
        f"Повторение: {PERIODS[entry.get('period', 'once')]}",
    ]
    period = entry.get("period", "once")
    if period != "once":
        until = entry.get("until")
        lines.append(
            f"Повторять до {until} включительно"
            if until
            else "Без даты окончания"
        )
    for field in ("room", "teacher", "place", "note"):
        if entry.get(field):
            lines.append(f"{FIELD_LABELS[field]}: {entry[field]}")
    return "\n".join(lines)


def scope_label(kind, scope):
    if kind == "class":
        return "Только эту пару" if scope == "one" else "Эту и все следующие"
    return (
        "Только это мероприятие" if scope == "one" else "Это и все следующие"
    )


def saved_message(draft):
    mode = draft["mode"]
    if mode == "task":
        return "Дело сохранено."
    is_class = draft["kind"] == "class"
    if mode == "entry":
        return "Пара сохранена." if is_class else "Мероприятие сохранено."
    if draft["scope"] == "following":
        action = "перенесены" if mode == "move" else "отменены"
        items = "Пары" if is_class else "Мероприятия"
        return f"{items} {action} начиная с выбранной даты."
    if mode == "move":
        return "Пара перенесена." if is_class else "Мероприятие перенесено."
    return "Пара отменена." if is_class else "Мероприятие отменено."


def review_text(draft):
    data = draft["values"]
    if draft["mode"] == "task":
        deadline = data.get("due_date")
        if not deadline:
            return f"Проверьте дело\n{data['title']}\nБез срока"
        deadline += f" {data.get('due_time') or 'до конца дня'}"
        return f"Проверьте дело\n{data['title']}\nСрок: {deadline}"
    if draft["mode"] == "entry":
        text = "Проверьте запись\n" + entry_card(
            dict(data, kind=draft["kind"])
        )
        if (
            draft.get("record_id") is not None
            and data.get("period", "once") != "once"
        ):
            what = (
                "этой пары"
                if draft["kind"] == "class"
                else "этого мероприятия"
            )
            text += (
                f"\n\nИзменятся все повторы {what}, в том числе прошедшие. "
                "Если вы меняли расписание с определенной даты, "
                "повторы до и после нее редактируются отдельно."
            )
        return text

    entry = draft["entry"]
    text = f"{entry['title']}\n{entry['day']} в {entry['start']}"
    if entry.get("period", "once") != "once":
        text += "\n" + scope_label(entry["kind"], draft["scope"])
    if draft["mode"] == "cancel":
        return f"Подтвердите отмену\n{text}"
    return (
        f"Проверьте перенос\n{text}\n"
        f"Перенести на {data['new_day']} в {data['new_start']}"
    )


def button_text(title):
    return " ".join(title.split())[:64]


async def send_list(message, sections, controls):
    # Keep each message within Telegram's text and keyboard limits.
    blocks, buttons, size = [], [], 0

    async def flush():
        await message.answer(
            "\n".join(blocks),
            reply_markup=inline(buttons) if buttons else None,
        )

    for heading, items in sections:
        if not items:
            continue
        for index, (line, button) in enumerate(items):
            new_section = not blocks or index == 0
            added_size = len(line) + len(heading) + 4
            if blocks and (size + added_size > 3400 or len(buttons) >= 25):
                await flush()
                blocks, buttons, size = [], [], 0
                new_section = True
            if new_section:
                blocks.append(f"\n{heading}" if blocks else heading)
            blocks.append(line[:3200])
            size += added_size
            if button:
                buttons.append([button])
    buttons.extend(controls)
    await flush()
