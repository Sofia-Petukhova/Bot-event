from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from . import forms
from .calendar import month_picker
from .views import (
    ENTRY_ADD,
    SECTION_LABELS,
    button_text,
    entry_caption,
    entry_key,
    entry_title,
    inline,
    main_keyboard,
    send_list,
    task_caption,
)

KRASNOYARSK = "Asia/Krasnoyarsk"
ZONES = {
    "Europe/Kaliningrad": "Калининград",
    "Europe/Moscow": "Москва",
    "Europe/Samara": "Самара",
    "Asia/Yekaterinburg": "Екатеринбург",
    "Asia/Omsk": "Омск",
    KRASNOYARSK: "Красноярск",
    "Asia/Irkutsk": "Иркутск",
    "Asia/Yakutsk": "Якутск",
    "Asia/Vladivostok": "Владивосток",
    "Asia/Magadan": "Магадан",
    "Asia/Kamchatka": "Камчатка",
    "UTC": "UTC",
}


def utc_now():
    return datetime.now(timezone.utc)


class Navigation:
    def __init__(self, app):
        self.app = app

    def local_now(self, zone):
        clock = getattr(self.app, "clock", utc_now)
        return clock().astimezone(ZoneInfo(zone))

    async def start(self, message: Message, state: FSMContext):
        await state.clear()
        if self.app.zone(message.from_user.id):
            await message.answer("Выберите раздел.", reply_markup=main_keyboard())
            return
        draft = {}
        await forms.store_phase(state, draft, "onboard")
        current = self.local_now(KRASNOYARSK).strftime("%H:%M")
        await message.answer(
            f"Сейчас в Красноярске {current} (UTC+7). Использовать этот часовой пояс?",
            reply_markup=inline(
                [
                    [forms.flow_button(draft, "Да", f"zone:{KRASNOYARSK}")],
                    [forms.flow_button(draft, "Выбрать другой часовой пояс", "zones")],
                ]
            ),
        )

    async def choose_zone(self, message, state, draft):
        await forms.store_phase(state, draft, "zone")
        buttons = [
            forms.flow_button(draft, label, f"zone:{zone}")
            for zone, label in ZONES.items()
        ]
        await message.answer(
            "Выберите город или введите часовой пояс IANA, например Europe/Moscow.",
            reply_markup=inline(
                [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
            ),
        )

    async def save_zone(self, message, state, owner, zone):
        try:
            tz = ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError):
            await message.answer("Не удалось найти этот пояс. Проверьте название IANA.")
            return
        self.app.set_zone(owner, tz.key)
        await state.clear()
        current = self.local_now(tz.key).strftime("%H:%M")
        await message.answer(
            f"Часовой пояс сохранён. Ваше местное время {current}.",
            reply_markup=main_keyboard(),
        )

    async def calendar(self, message, state, draft, day):
        await forms.store_phase(state, draft, "browse")
        await self.show_picker(message, draft, day)

    async def show_picker(self, message, draft, day):
        month, markup = month_picker(day, draft["token"])
        await message.answer(
            f"{month}\nВыберите день или введите дату в формате ГГГГ-ММ-ДД.",
            reply_markup=markup,
        )

    async def task_list(self, message, owner, local_now, done=False):
        tasks = self.app.tasks(owner, done=done)
        title = "Выполненные дела" if done else "Открытые дела"
        controls = [
            [("Открытые", "tasks:open") if done else ("Выполненные", "tasks:done")],
            [("Добавить дело", "new:task")],
        ]
        if not tasks:
            await message.answer(
                f"{title}\nСписок пуст.", reply_markup=inline(controls)
            )
            return
        items = [
            (
                task_caption(task, local_now),
                (button_text(task["title"]), f"task:{task['id']}:{int(done)}"),
            )
            for task in tasks
        ]
        await send_list(message, [(title, items)], controls)

    async def agenda(self, message, owner, day, local_now, today=False, kind=None):
        data = self.app.agenda(owner, day.isoformat(), today=today)
        entries = data["entries"]
        if kind:
            entries = [entry for entry in entries if entry["kind"] == kind]
        items = [
            (
                entry_caption(entry),
                (button_text(entry_title(entry)), f"entry:view:{entry_key(entry)}"),
            )
            for entry in sorted(entries, key=lambda entry: entry["start"])
        ]
        sections = [
            (
                f"{day.isoformat()} · {SECTION_LABELS.get(kind, 'Пары и мероприятия')}",
                items,
            )
        ]
        controls = [[("Выбрать дату", f"pick:{kind or 'all'}:{day.isoformat()}")]]
        if kind:
            controls.insert(0, [(ENTRY_ADD[kind], f"new:{kind}")])
        else:
            for key, label in (
                ("tasks", "Дела со сроком"),
                ("overdue", "Просроченные дела"),
            ):
                tasks = [
                    (
                        task_caption(task, local_now),
                        (
                            button_text(task["title"]),
                            f"task:{task['id']}:{int(task['done'])}",
                        ),
                    )
                    for task in data[key]
                ]
                sections.append((label, tasks))
        if any(items for _, items in sections):
            if not items:
                sections[0] = (f"{day.isoformat()}", [("Нет пар и мероприятий.", None)])
            await send_list(message, sections, controls)
        else:
            await message.answer(
                f"{day.isoformat()}\nНа эту дату ничего не запланировано.",
                reply_markup=inline(controls),
            )
