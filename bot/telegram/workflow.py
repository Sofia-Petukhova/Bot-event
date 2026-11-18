from . import forms
from .calendar import parse_day
from .navigation import ZONES
from .views import entry_key, main_keyboard


class Workflow:
    def __init__(self, app, navigation, records):
        self.app = app
        self.navigation = navigation
        self.records = records

    async def start_new(self, message, state, kind):
        is_task = kind == "task"
        fields = forms.TASK_FIELDS if is_task else forms.ENTRY_FIELDS[kind]
        draft = {
            "mode": "task" if is_task else "entry",
            "kind": kind,
            "values": {},
            "fields": fields,
            "field": fields[0],
        }
        await forms.ask_field(message, state, draft)

    async def selected_day(self, message, state, draft, owner, local_now, value):
        if draft["phase"] == "field":
            await forms.accept_value(message, state, draft, value)
            return
        try:
            day = parse_day(value)
        except ValueError:
            await message.answer("Введите существующую дату в формате ГГГГ-ММ-ДД.")
            return
        await state.clear()
        await self.navigation.agenda(
            message, owner, day, local_now, kind=draft.get("kind")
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
                if "end" in changed:
                    self.app.edit_entry(
                        owner, key, changed, original_day=draft["entry"]["original_day"]
                    )
                elif changed:
                    self.app.edit_entry(owner, key, changed)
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
                    return "Вхождение изменилось. Откройте сводку заново."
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
                        owner, entry["id"], entry["original_day"], draft["scope"]
                    )
        except LookupError:
            await state.clear()
            return "Запись недоступна. Откройте список заново."
        except ValueError as error:
            await message.answer(f"Не удалось сохранить изменения. {error}")
            await forms.show_review(message, state, draft)
            return None

        # Consume the token before sending the result, which can fail independently.
        await state.clear()
        results = {
            "task": "Дело сохранено.",
            "entry": "Запись сохранена.",
            "move": "Запись перенесена.",
            "cancel": "Запись отменена.",
        }
        await message.answer(results[mode], reply_markup=main_keyboard())
        return None

    async def flow_callback(self, message, state, owner, zone, draft, payload):
        action, *args = payload
        phase = draft["phase"]
        if phase == "onboard" and action == "zones":
            await self.navigation.choose_zone(message, state, draft)
        elif (
            phase in {"onboard", "zone"}
            and action == "zone"
            and len(args) == 1
            and args[0] in ZONES
        ):
            await self.navigation.save_zone(message, state, owner, args[0])
        elif not zone:
            return "Сначала укажите часовой пояс."
        elif action == "abort":
            await state.clear()
            await message.answer("Ввод отменён.", reply_markup=main_keyboard())
        elif (
            phase == "scope" and action == "scope" and args in (["one"], ["following"])
        ):
            await self.records.choose_scope(message, state, draft, args[0])
        elif phase == "review" and action == "confirm":
            return await self.confirm(message, state, draft, owner)
        elif phase == "review" and action == "correct" and draft["mode"] != "cancel":
            await forms.choose_field(message, state, draft)
        elif phase == "correct" and action == "review":
            await forms.show_review(message, state, draft)
        elif phase == "correct" and action == "field" and len(args) == 1:
            field = args[0]
            if field in draft["fields"] and forms.applicable(field, draft["values"]):
                draft.update(field=field, correcting=True)
                await forms.ask_field(message, state, draft)
        elif phase == "field" or phase == "browse":
            await self.field_callback(message, state, owner, zone, draft, action, args)
        return None

    async def field_callback(self, message, state, owner, zone, draft, action, args):
        field = draft.get("field")
        phase = draft["phase"]
        pickable = phase == "browse" or field in forms.DATE_FIELDS
        local_now = self.navigation.local_now(zone)
        if pickable and action == "month" and len(args) == 1:
            await self.navigation.show_picker(message, draft, parse_day(args[0]))
        elif pickable and action == "day" and len(args) == 1:
            await self.selected_day(message, state, draft, owner, local_now, args[0])
        elif pickable and action == "close":
            if phase == "field":
                await forms.ask_field(message, state, draft)
            else:
                await state.clear()
                await message.answer("Календарь закрыт.", reply_markup=main_keyboard())
        elif field in forms.DATE_FIELDS and action == "picker":
            values = draft["values"]
            value = values.get(field) or draft.get("entry", {}).get("day")
            if field == "until" and forms.until_needs_replacement(values):
                value = values["day"]
            day = parse_day(value) if value else local_now.date()
            await self.navigation.show_picker(message, draft, day)
        elif action == "skip" and (
            field in forms.OPTIONAL or (field == "period" and draft["kind"] == "event")
        ):
            await forms.accept_value(message, state, draft, None)
        elif action == "value" and len(args) == 1 and field == "period":
            await forms.accept_value(message, state, draft, args[0])
        elif (
            action == "value"
            and len(args) == 1
            and field == "lesson_type"
            and not draft.get("custom")
            and args[0] in {"0", "1", "2", "3", "4"}
        ):
            lesson_type = forms.LESSON_TYPES[int(args[0])]
            if lesson_type == "Другое":
                draft["custom"] = True
                await forms.ask_field(message, state, draft)
            else:
                await forms.accept_value(message, state, draft, lesson_type)
