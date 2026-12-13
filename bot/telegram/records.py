from . import forms
from .calendar import parse_day
from .views import entry_card, entry_key, inline, task_caption


def parse_id(value):
    if (
        not value.isascii()
        or not value.isdecimal()
        or not 1 <= len(value) <= 19
    ):
        raise ValueError("Запись недоступна.")
    key = int(value)
    if not 0 < key <= 2**63 - 1:
        raise ValueError("Запись недоступна.")
    return key


class Records:
    def __init__(self, app):
        self.app = app

    async def task_card(
        self, message, owner, local_now, key, done, edit, state
    ):
        task = self.app.task(owner, key, done=done)
        if task is None:
            return "Дело недоступно. Откройте список заново."
        if edit:
            await self.edit_task(message, state, task)
        else:
            controls = []
            if not done:
                controls = [
                    [
                        ("Готово", f"done:{key}"),
                        ("Изменить", f"edit-task:{key}"),
                    ],
                ]
            controls.append(
                [("К делам", "tasks:done" if done else "tasks:open")]
            )
            await message.answer(
                task_caption(task, local_now), reply_markup=inline(controls)
            )
        return None

    async def edit_task(self, message, state, task):
        draft = {
            "mode": "task",
            "record_id": task["id"],
            "fields": forms.TASK_FIELDS,
            "values": {field: task[field] for field in forms.TASK_FIELDS},
        }
        await forms.choose_field(message, state, draft)

    async def entry_action(self, message, state, owner, payload):
        action, key, day, original_day = payload
        key = parse_id(key)
        parse_day(day)
        parse_day(original_day)
        entry = next(
            (
                dict(entry)
                for entry in self.app.entries(owner, day)
                if entry["id"] == key and entry["original_day"] == original_day
            ),
            None,
        )
        if entry is None:
            return "Запись недоступна. Откройте сводку заново."
        kind = entry["kind"]
        if action == "view":
            entry_ref = entry_key(entry)
            cancel_label = (
                "Отменить пару" if kind == "class" else "Отменить встречу"
            )
            controls = inline(
                [
                    [
                        ("Изменить", f"entry:edit:{entry_ref}"),
                        ("Перенести", f"entry:move:{entry_ref}"),
                    ],
                    [(cancel_label, f"entry:cancel:{entry_ref}")],
                ]
            )
            await message.answer(entry_card(entry), reply_markup=controls)
        elif action == "edit":
            draft = {
                "mode": "entry",
                "kind": kind,
                "record_id": key,
                "entry": entry,
                "values": dict(entry),
                "fields": forms.ENTRY_EDITS[kind],
            }
            await forms.choose_field(message, state, draft)
        elif action in {"move", "cancel"}:
            draft = {
                "mode": action,
                "kind": kind,
                "entry": entry,
                "values": {},
            }
            if entry.get("period", "once") == "once":
                await self.choose_scope(message, state, draft, "one")
            else:
                await forms.store_phase(state, draft, "scope")
                label = (
                    "Только эту пару"
                    if kind == "class"
                    else "Только эту встречу"
                )
                await message.answer(
                    "Выберите, какие вхождения изменить.",
                    reply_markup=inline(
                        [
                            [forms.flow_button(draft, label, "scope:one")],
                            [
                                forms.flow_button(
                                    draft,
                                    "Эту и все следующие",
                                    "scope:following",
                                )
                            ],
                            [
                                forms.flow_button(
                                    draft, "Отменить ввод", "abort"
                                )
                            ],
                        ]
                    ),
                )
        return None

    async def choose_scope(self, message, state, draft, scope):
        draft["scope"] = scope
        if draft["mode"] == "move":
            draft["fields"] = forms.MOVE_FIELDS
            draft["field"] = forms.MOVE_FIELDS[0]
            await forms.ask_field(message, state, draft)
        else:
            await forms.show_review(message, state, draft)
