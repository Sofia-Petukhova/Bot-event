import re
from secrets import token_hex

from aiogram.exceptions import TelegramBadRequest

from bot.schedule import period_allowed

from .calendar import parse_day
from .views import FIELD_LABELS, MAIN_MENU_LABEL, PERIODS, inline, review_text

TASK_FIELDS = ("title", "due_date", "due_time")
ENTRY_FIELDS = {
    "class": (
        "title",
        "day",
        "start",
        "end",
        "period",
        "until",
        "room",
        "teacher",
        "lesson_type",
    ),
    "event": ("title", "day", "start", "period", "until", "place", "note"),
}
ENTRY_EDITS = {
    "class": ("title", "end", "room", "teacher", "lesson_type"),
    "event": ("title", "place", "note"),
}
MOVE_FIELDS = ("new_day", "new_start")
DATE_FIELDS = ("day", "due_date", "until", "new_day")
TIME_FIELDS = ("start", "end", "due_time", "new_start")
HOURS = tuple(f"{i:02}" for i in range(24))
MINUTES = tuple(f"{i:02}" for i in range(60))
OPTIONAL = (
    "due_date",
    "due_time",
    "until",
    "room",
    "teacher",
    "lesson_type",
    "place",
    "note",
)
LESSON_TYPES = {
    "0": "Лекция",
    "1": "Практика",
    "2": "Лабораторная",
    "3": "Семинар",
    "4": "Другое",
}
TITLE_PROMPTS = {
    "task": "Введите название дела.",
    "class": "Введите название пары.",
    "event": "Введите название мероприятия.",
}
PROMPTS = {
    "due_date": (
        "К какому дню нужно закончить дело?\n"
        "Выберите дату или введите ее в формате ГГГГ-ММ-ДД. "
        'Если срока нет, нажмите "Пропустить".'
    ),
    "new_day": (
        "На какой день перенести? Выберите дату "
        "или введите ее в формате ГГГГ-ММ-ДД."
    ),
    "until": (
        "До какого числа повторять?\n"
        "Выберите дату или введите ее в формате ГГГГ-ММ-ДД. "
        "Этот день тоже учитывается. "
        'Если даты окончания нет, нажмите "Пропустить".'
    ),
    "start": "Выберите время начала или напишите его, например 09:30.",
    "end": (
        "Во сколько закончится пара? "
        "Выберите время или напишите его, например 11:30."
    ),
    "due_time": (
        "К какому времени нужно закончить дело?\n"
        "Выберите время или напишите его, например 18:30. "
        'Нажмите "Пропустить", чтобы оставить срок до конца дня.'
    ),
    "new_start": (
        "На какое время перенести? "
        "Выберите время или напишите его, например 14:30."
    ),
    "room": "В какой аудитории пройдет пара?",
    "teacher": "Кто ведет пару? Напишите имя или фамилию преподавателя.",
    "lesson_type": "Выберите тип занятия.",
    "place": "Где пройдет мероприятие? Укажите место или пришлите ссылку.",
    "note": "Что еще важно помнить? Добавьте заметку или пропустите этот шаг.",
}


def flow_button(draft, text, action):
    return text, f"f:{draft['token']}:{action}"


def menu_button(draft):
    return flow_button(draft, MAIN_MENU_LABEL, "abort")


async def store_phase(state, draft, phase):
    draft["token"] = token_hex(6)
    draft["phase"] = phase
    await state.set_data({"flow": draft})


def can_skip(field, kind):
    return field in OPTIONAL or (field == "period" and kind == "event")


def applicable(field, values):
    return (field != "due_time" or bool(values.get("due_date"))) and (
        field != "until" or values.get("period") != "once"
    )


def until_needs_replacement(values):
    until = values.get("until")
    return until is not None and until < values["day"]


def field_controls(draft):
    rows = []
    if can_skip(draft["field"], draft.get("kind")):
        rows.append([flow_button(draft, "Пропустить", "skip")])
    rows.append([menu_button(draft)])
    return rows


def field_keyboard(draft):
    field = draft["field"]
    rows = []
    if field in DATE_FIELDS:
        rows.append([flow_button(draft, "Открыть календарь", "picker")])
    elif field in TIME_FIELDS:
        rows.append([flow_button(draft, "Выбрать время", "time")])
    elif field == "period":
        rows.extend(
            [flow_button(draft, label, f"value:{value}")]
            for value, label in PERIODS.items()
            if period_allowed(draft["kind"], value)
        )
    elif field == "lesson_type" and not draft.get("custom"):
        rows.extend(
            [flow_button(draft, label, f"value:{index}")]
            for index, label in LESSON_TYPES.items()
        )
    return inline(rows + field_controls(draft))


def field_prompt(draft):
    field = draft["field"]
    if field == "title":
        return TITLE_PROMPTS[draft.get("kind", "task")]
    if field == "day":
        name = "пары" if draft["kind"] == "class" else "мероприятия"
        return f"Выберите дату {name} или введите ее в формате ГГГГ-ММ-ДД."
    if field == "period":
        if draft["kind"] == "class":
            return "Как часто проходит эта пара?"
        return "Как часто проходит это мероприятие?"
    if field == "lesson_type" and draft.get("custom"):
        return 'Введите свой вариант, например "Консультация".'
    if field == "until" and until_needs_replacement(draft["values"]):
        day = draft["values"]["day"]
        until = draft["values"]["until"]
        return (
            f"Вы перенесли начало на {day}, а повторы заканчиваются {until}. "
            f"Выберите {day} или более позднюю дату. "
            'Чтобы повторять без даты окончания, нажмите "Пропустить".'
        )
    return PROMPTS[field]


async def ask_field(message, state, draft, *, prompt=None):
    await store_phase(state, draft, "field")
    await message.answer(
        prompt or field_prompt(draft), reply_markup=field_keyboard(draft)
    )


def time_keyboard(draft):
    choosing_hour = draft["hour"] is None
    action, values = ("hour", HOURS) if choosing_hour else ("minute", MINUTES)
    buttons = [flow_button(draft, n, f"{action}:{n}") for n in values]
    rows = [buttons[i : i + 6] for i in range(0, len(buttons), 6)]
    controls = [flow_button(draft, "Ввести вручную", "manual")]
    if not choosing_hour:
        controls.insert(0, flow_button(draft, "К часам", "time"))
    rows.append(controls)
    return inline(rows + field_controls(draft))


async def show_time_picker(message, state, draft, hour=None):
    draft["hour"] = hour
    draft["time_message"] = message.message_id
    await store_phase(state, draft, "field")
    label = FIELD_LABELS[draft["field"]]
    if hour is None:
        prompt = f"{label}\nВыберите часы."
    else:
        prompt = f"{label} {hour}:__\nВыберите минуты."
    text = f"{prompt}\nМожно ввести время целиком, например 09:30."
    markup = time_keyboard(draft)
    try:
        await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        sent = await message.answer(text, reply_markup=markup)
        draft["time_message"] = sent.message_id
        await state.set_data({"flow": draft})


async def close_time_picker(message, draft, value=None):
    message_id = draft.pop("time_message", None)
    draft.pop("hour", None)
    if message_id is None:
        return
    label = FIELD_LABELS[draft["field"]]
    text = f"{label}: {value}" if value else "Выбор времени закрыт."
    try:
        await message.bot.edit_message_text(
            text, chat_id=message.chat.id, message_id=message_id
        )
    except TelegramBadRequest:
        # A deleted picker should not prevent saving the value.
        pass


async def show_review(message, state, draft):
    await store_phase(state, draft, "review")
    rows = [[flow_button(draft, "Подтвердить", "confirm")]]
    if draft["mode"] != "cancel":
        rows.append([flow_button(draft, "Исправить", "correct")])
    rows.append([menu_button(draft)])
    await message.answer(review_text(draft), reply_markup=inline(rows))


async def choose_field(message, state, draft):
    await store_phase(state, draft, "correct")
    rows = [
        [flow_button(draft, FIELD_LABELS[field], f"field:{field}")]
        for field in draft["fields"]
        if applicable(field, draft["values"])
    ]
    rows.append([flow_button(draft, "К карточке", "review")])
    rows.append([menu_button(draft)])
    await message.answer("Что хотите изменить?", reply_markup=inline(rows))


def validate_date_field(field, value, values):
    parse_day(value)
    if field == "until" and value < values["day"]:
        raise ValueError(
            f"Повторы начинаются {values['day']}. "
            "Выберите этот день или более позднюю дату."
        )


def validate_time_field(field, value, values):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError(
            "Проверьте время. Введите его в формате ЧЧ:ММ, например 09:30, "
            "или выберите кнопкой ниже."
        )
    other_field = {"start": "end", "end": "start"}.get(field)
    if other_field and value == values.get(other_field):
        raise ValueError(
            "Начало и конец пары совпадают. Выберите другое время."
        )


def clean_value(field, value, draft):
    if value is None:
        if not can_skip(field, draft.get("kind")):
            raise ValueError(
                "Этот шаг нельзя пропустить. " + field_prompt(draft)
            )
        return "once" if field == "period" else None
    value = value.strip()
    if not value:
        raise ValueError("Пришлите ответ текстом. " + field_prompt(draft))
    values = draft["values"]
    if field in DATE_FIELDS:
        validate_date_field(field, value, values)
    elif field in TIME_FIELDS:
        validate_time_field(field, value, values)
    elif field == "period":
        if not period_allowed(draft["kind"], value):
            raise ValueError("Выберите один из вариантов повтора ниже.")
    else:
        limit = 1000 if field == "note" else 180
        if len(value) > limit:
            raise ValueError(f"Сократите текст до {limit} символов.")
    return value


async def accept_text(message, state, draft, value):
    field = draft["field"]
    if field == "period" or (
        field == "lesson_type" and not draft.get("custom")
    ):
        prompt = f"{field_prompt(draft)} Нажмите на нужный вариант ниже."
        await ask_field(message, state, draft, prompt=prompt)
        return
    await accept_value(message, state, draft, value)


async def accept_value(message, state, draft, value):
    field = draft["field"]
    try:
        value = clean_value(field, value, draft)
    except ValueError as error:
        await close_time_picker(message, draft)
        await ask_field(message, state, draft, prompt=str(error))
        return
    await close_time_picker(message, draft, value)
    draft.pop("calendar_day", None)
    values = draft["values"]
    changes = {field: value}
    if field == "due_date" and value is None:
        changes["due_time"] = None
    elif field == "period" and value == "once":
        changes["until"] = None
    values.update(changes)
    if draft.get("record_id") is not None:
        draft.setdefault("changed", {}).update(changes)
    draft.pop("custom", None)
    if field == "day" and until_needs_replacement(values):
        draft["field"] = "until"
        await ask_field(message, state, draft)
        return
    if draft.pop("correcting", False):
        await show_review(message, state, draft)
        return
    fields = draft["fields"]
    start = fields.index(field) + 1
    for next_field in fields[start:]:
        if next_field not in values and applicable(next_field, values):
            draft["field"] = next_field
            await ask_field(message, state, draft)
            return
    await show_review(message, state, draft)
