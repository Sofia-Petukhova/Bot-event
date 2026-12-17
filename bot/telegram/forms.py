import re
from secrets import token_hex

from aiogram.types import ReplyKeyboardRemove

from bot.schedule import period_allowed

from .calendar import parse_day
from .views import FIELD_LABELS, PERIODS, inline, review_text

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
PROMPTS = {
    "title": "Введите название.",
    "day": (
        "Выберите дату первого вхождения или введите её в формате ГГГГ-ММ-ДД."
    ),
    "due_date": "Выберите дату дедлайна или введите её в формате ГГГГ-ММ-ДД.",
    "new_day": "Выберите новую дату или введите её в формате ГГГГ-ММ-ДД.",
    "until": (
        "Выберите последний день повторов включительно "
        "или введите его в формате ГГГГ-ММ-ДД."
    ),
    "start": "Введите время начала в формате ЧЧ:ММ.",
    "end": "Введите время окончания в формате ЧЧ:ММ.",
    "due_time": "Введите время дедлайна в формате ЧЧ:ММ.",
    "new_start": "Введите новое время начала в формате ЧЧ:ММ.",
    "period": "Выберите частоту повторения.",
    "room": "Введите аудиторию.",
    "teacher": "Введите фамилию или ФИО преподавателя.",
    "lesson_type": "Выберите тип занятия.",
    "place": "Введите место.",
    "note": "Введите заметку.",
}


def flow_button(draft, text, action):
    return text, f"f:{draft['token']}:{action}"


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


async def ask_field(message, state, draft):
    if draft["field"] == "title" and not draft.get("keyboard_hidden"):
        await message.answer(
            "Чтобы вернуться в меню, нажмите «Отменить ввод».",
            reply_markup=ReplyKeyboardRemove(),
        )
        draft["keyboard_hidden"] = True
    await store_phase(state, draft, "field")
    field = draft["field"]
    rows = []
    if field in DATE_FIELDS:
        rows.append([flow_button(draft, "Открыть календарь", "picker")])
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
    if can_skip(field, draft.get("kind")):
        rows.append([flow_button(draft, "Пропустить", "skip")])
    rows.append([flow_button(draft, "Отменить ввод", "abort")])
    prompt = PROMPTS[field]
    if field == "lesson_type" and draft.get("custom"):
        prompt = "Введите свой тип занятия."
    elif field == "until" and until_needs_replacement(draft["values"]):
        prompt = (
            "Прежняя дата окончания раньше новой первой даты. "
            "Укажите новый последний день повторов в формате ГГГГ-ММ-ДД "
            "или нажмите «Пропустить», чтобы снять ограничение."
        )
    await message.answer(prompt, reply_markup=inline(rows))


async def show_review(message, state, draft):
    await store_phase(state, draft, "review")
    rows = [[flow_button(draft, "Подтвердить", "confirm")]]
    if draft["mode"] != "cancel":
        rows.append([flow_button(draft, "Исправить", "correct")])
    rows.append([flow_button(draft, "Отменить ввод", "abort")])
    await message.answer(review_text(draft), reply_markup=inline(rows))


async def choose_field(message, state, draft):
    await store_phase(state, draft, "correct")
    rows = [
        [flow_button(draft, FIELD_LABELS[field], f"field:{field}")]
        for field in draft["fields"]
        if applicable(field, draft["values"])
    ]
    rows.append([flow_button(draft, "К карточке", "review")])
    rows.append([flow_button(draft, "Отменить ввод", "abort")])
    await message.answer("Какое поле изменить?", reply_markup=inline(rows))


def validate_date_field(field, value, values):
    parse_day(value)
    if field == "until" and value < values["day"]:
        raise ValueError(
            "Последний день повторов должен быть не раньше первой даты."
        )


def validate_time_field(field, value, values):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("Введите время в формате ЧЧ:ММ, например 09:30.")
    other_field = {"start": "end", "end": "start"}.get(field)
    if other_field and value == values.get(other_field):
        raise ValueError("Время начала и окончания должно различаться.")


def clean_value(field, value, draft):
    if value is None:
        if not can_skip(field, draft.get("kind")):
            raise ValueError("Это поле обязательно.")
        return "once" if field == "period" else None
    value = value.strip()
    if not value:
        raise ValueError("Введите непустое значение.")
    values = draft["values"]
    if field in DATE_FIELDS:
        validate_date_field(field, value, values)
    elif field in TIME_FIELDS:
        validate_time_field(field, value, values)
    elif field == "period":
        if not period_allowed(draft["kind"], value):
            raise ValueError("Выберите частоту кнопкой.")
    elif len(value) > (1000 if field == "note" else 180):
        raise ValueError("Сократите текст и попробуйте ещё раз.")
    return value


async def accept_value(message, state, draft, value):
    field = draft["field"]
    try:
        value = clean_value(field, value, draft)
    except ValueError as error:
        await message.answer(str(error))
        return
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
        if applicable(next_field, values):
            draft["field"] = next_field
            await ask_field(message, state, draft)
            return
    await show_review(message, state, draft)
