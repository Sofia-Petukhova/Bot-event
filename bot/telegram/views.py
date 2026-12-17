from datetime import timezone

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot.tasks import time_until_deadline

PERIODS = {
    "once": "Однократно",
    "daily": "Ежедневно",
    "weekly": "Еженедельно",
    "biweekly": "Раз в две недели",
}

TIMEZONE_BUTTON = "Часовой пояс"
DEADLINE_MARKERS = {"later": "🟢", "soon": "🟡", "urgent": "🟠"}
MAIN_BUTTONS = (
    ("Сегодня", "Выбрать дату"),
    ("Расписание", "Дела"),
    ("Мероприятия", TIMEZONE_BUTTON),
)
ENTRY_LABELS = {"class": "Пара", "event": "Мероприятие"}
ENTRY_ADD = {"class": "Добавить пару", "event": "Добавить мероприятие"}
SECTION_LABELS = {"class": "Расписание", "event": "Мероприятия"}
FIELD_LABELS = {
    "title": "Название",
    "due_date": "Дата дедлайна",
    "due_time": "Время дедлайна",
    "day": "Дата",
    "start": "Время начала",
    "end": "Время окончания",
    "period": "Повторение",
    "until": "Последний день повторов",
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
        interval += f"–{entry['end']}"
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
        until = entry.get("until") or "Без ограничения"
        lines.append(f"Последний день повторов: {until}")
    for field in ("room", "teacher", "place", "note"):
        if entry.get(field):
            lines.append(f"{FIELD_LABELS[field]}: {entry[field]}")
    return "\n".join(lines)


def review_text(draft):
    data = draft["values"]
    if draft["mode"] == "task":
        deadline = data.get("due_date") or "Без дедлайна"
        if data.get("due_date"):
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
            text += (
                "\n\nИзменения применятся ко всем вхождениям выбранной серии. "
                "Если серия разделена переносом, "
                "изменится только выбранная часть."
            )
        return text

    entry = draft["entry"]
    scope = draft["scope"]
    if scope == "following":
        selection = "Это и все следующие вхождения"
    elif entry["kind"] == "class":
        selection = "Только эту пару"
    else:
        selection = "Только эту встречу"
    text = f"{entry['title']}\n{entry['day']} {entry['start']}\n{selection}"
    if draft["mode"] == "cancel":
        return f"Подтвердите отмену\n{text}"
    return (
        f"Проверьте перенос\n{text}\n"
        f"Новая дата: {data['new_day']} {data['new_start']}"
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
