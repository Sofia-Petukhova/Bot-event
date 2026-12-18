from . import forms
from .calendar import parse_day
from .navigation import ZONES
from .views import (
    MAIN_MENU_LABEL,
    entry_key,
    inline,
    main_keyboard,
    saved_message,
)


class Workflow:
    def __init__(self, app, navigation, records):
        self.app = app
        self.navigation = navigation
        self.records = records

    async def start_new(self, message, state, kind, day=None):
        current = (await state.get_data()).get("flow", {})
        if current.get("mode") in {"task", "entry", "move", "cancel"}:
            if current.get("phase") == "field" and current["field"] == "title":
                return "Я уже жду название. Напишите его в чате."
            return f'Закончите текущий шаг или нажмите "{MAIN_MENU_LABEL}".'
        is_task = kind == "task"
        fields = forms.TASK_FIELDS if is_task else forms.ENTRY_FIELDS[kind]
        values = {}
        if day is not None:
            values["due_date" if is_task else "day"] = day.isoformat()
        draft = {
            "mode": "task" if is_task else "entry",
            "kind": kind,
            "values": values,
            "fields": fields,
            "field": fields[0],
        }
        await forms.ask_field(message, state, draft)
        return None

    async def selected_day(
        self, message, state, draft, owner, local_now, value
    ):
        if draft["phase"] == "field":
            await forms.accept_value(message, state, draft, value)
            return
        try:
            day = parse_day(value)
        except ValueError as error:
            await forms.store_phase(state, draft, "browse")
            rows = [
                [forms.flow_button(draft, "Открыть календарь", "picker")],
                [forms.flow_button(draft, MAIN_MENU_LABEL, "close")],
            ]
            await message.answer(str(error), reply_markup=inline(rows))
            return
        await state.clear()
        await self.navigation.agenda(
            message,
            owner,
            day,
            local_now,
            kind=draft.get("kind"),
            from_calendar=True,
        )

    async def confirm(self, message, state, draft, owner):
        mode = draft["mode"]
        key = draft.get("record_id")
        values = draft["values"]
        try:
            if mode == "task":
                self.app.save_task(
                    owner,
                    values["title"],
                    values.get("due_date"),
                    values.get("due_time"),
                    task_id=key,
                )
            elif mode == "entry" and key is None:
                self.app.save_entry(owner, kind=draft["kind"], **values)
            elif mode == "entry":
                changed = draft.get("changed", {})
                if changed:
                    self.app.edit_entry(
                        owner,
                        key,
                        changed,
                        original_day=draft["entry"]["original_day"],
                    )
            else:
                entry = draft["entry"]
                current = next(
                    (
                        row
                        for row in self.app.entries(owner, entry["day"])
                        if entry_key(row) == entry_key(entry)
                        and row["start"] == entry["start"]
                    ),
                    None,
                )
                if current is None:
                    await state.clear()
                    return (
                        "Расписание изменилось. Откройте нужную дату "
                        "и выберите запись заново."
                    )
                if mode == "move":
                    self.app.move(
                        owner,
                        entry["id"],
                        entry["original_day"],
                        values["new_day"],
                        values["new_start"],
                        draft["scope"],
                    )
                else:
                    self.app.cancel(
                        owner,
                        entry["id"],
                        entry["original_day"],
                        draft["scope"],
                    )
        except LookupError:
            await state.clear()
            return "Не могу найти запись. Откройте список заново."
        except ValueError as error:
            await message.answer(f"Не удалось сохранить изменения. {error}")
            await forms.show_review(message, state, draft)
            return None

        # Discard the token even if sending the confirmation fails.
        await state.clear()
        await message.answer(
            saved_message(draft), reply_markup=main_keyboard()
        )
        return None

    async def flow_callback(self, message, state, owner, zone, draft, payload):
        action, *args = payload
        phase = draft["phase"]
        if (
            phase == "zone"
            and action == "zone"
            and len(args) == 1
            and args[0] in ZONES
        ):
            await self.navigation.save_zone(message, state, owner, args[0])
        elif not zone:
            return "Сначала укажите часовой пояс."
        elif action == "abort":
            await forms.close_time_picker(message, draft)
            await state.clear()
            text = (
                "Часовой пояс не изменен."
                if phase == "zone"
                else "Вы вернулись в главное меню без сохранения изменений."
            )
            await message.answer(text, reply_markup=main_keyboard())
        elif (
            phase == "scope"
            and action == "scope"
            and args in (["one"], ["following"])
        ):
            await self.records.choose_scope(message, state, draft, args[0])
        elif phase == "review" and action == "confirm":
            return await self.confirm(message, state, draft, owner)
        elif (
            phase == "review"
            and action == "correct"
            and draft["mode"] != "cancel"
        ):
            await forms.choose_field(message, state, draft)
        elif phase == "correct":
            await self.correct_field(message, state, draft, action, args)
        elif phase in {"field", "browse"}:
            await self.field_callback(
                message, state, owner, zone, draft, action, args
            )
        return None

    async def correct_field(self, message, state, draft, action, args):
        if action == "review":
            await forms.show_review(message, state, draft)
        elif action == "field" and len(args) == 1:
            field = args[0]
            if field in draft["fields"] and forms.applicable(
                field, draft["values"]
            ):
                draft.update(field=field, correcting=True)
                await forms.ask_field(message, state, draft)

    async def field_callback(
        self, message, state, owner, zone, draft, action, args
    ):
        field = draft.get("field")
        if action == "skip" and forms.can_skip(field, draft.get("kind")):
            await forms.accept_value(message, state, draft, None)
            return
        if action == "value" and len(args) == 1:
            await self.select_value(message, state, draft, args[0])
            return
        if field in forms.TIME_FIELDS:
            await self.time_callback(message, state, draft, action, args)
        elif draft["phase"] == "browse" or field in forms.DATE_FIELDS:
            await self.calendar_callback(
                message, state, owner, zone, draft, action, args
            )

    async def time_callback(self, message, state, draft, action, args):
        if action == "time" and not args:
            await forms.show_time_picker(message, state, draft)
        elif "time_message" not in draft:
            return
        elif action == "manual" and not args:
            await forms.close_time_picker(message, draft)
            await forms.ask_field(
                message,
                state,
                draft,
                prompt="Введите время в формате ЧЧ:ММ, например 09:30.",
            )
        elif len(args) == 1:
            value = args[0]
            hour = draft["hour"]
            if action == "hour" and hour is None and value in forms.HOURS:
                await forms.show_time_picker(message, state, draft, value)
            elif action == "minute" and hour and value in forms.MINUTES:
                await forms.accept_value(
                    message, state, draft, f"{hour}:{value}"
                )

    async def calendar_callback(
        self, message, state, owner, zone, draft, action, args
    ):
        phase = draft["phase"]
        local_now = self.navigation.local_now(zone)
        if action == "month" and len(args) == 1:
            await self.navigation.show_picker(
                message, state, draft, parse_day(args[0])
            )
        elif action == "day" and len(args) == 1:
            await self.selected_day(
                message, state, draft, owner, local_now, args[0]
            )
        elif action == "close":
            if phase == "field":
                await forms.ask_field(message, state, draft)
            else:
                await state.clear()
                await message.answer(
                    "Календарь закрыт.", reply_markup=main_keyboard()
                )
        elif action == "picker":
            value = draft.get("calendar_day")
            if not value and phase == "field":
                field, values = draft["field"], draft["values"]
                value = values.get(field) or draft.get("entry", {}).get("day")
                if field == "until" and forms.until_needs_replacement(values):
                    value = values["day"]
            day = parse_day(value) if value else local_now.date()
            await self.navigation.show_picker(message, state, draft, day)

    async def select_value(self, message, state, draft, value):
        field = draft.get("field")
        if field == "period":
            await forms.accept_value(message, state, draft, value)
        elif (
            field == "lesson_type"
            and not draft.get("custom")
            and value in forms.LESSON_TYPES
        ):
            lesson_type = forms.LESSON_TYPES[value]
            if lesson_type == "Другое":
                draft["custom"] = True
                await forms.ask_field(message, state, draft)
            else:
                await forms.accept_value(message, state, draft, lesson_type)
