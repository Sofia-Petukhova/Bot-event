from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram.fsm.context import FSMContext
from aiogram.types import Message, ReplyKeyboardRemove

from . import forms, zone_change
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
    task_items,
)

WELCOME = (
    "Привет! Я «Зачётный план». Помогу составить расписание "
    "и напомню о важных делах и встречах.\n\n"
    "«Сегодня» — расписание дня и срочные дела.\n"
    "«Выбрать дату» — планы на любой день.\n"
    "«Расписание» — добавляйте и переносите пары.\n"
    "«Дела» — задавайте сроки и отмечайте выполненные задачи.\n"
    "«Мероприятия» — встречи и консультации.\n"
    "«Часовой пояс» — смена города и местного времени.\n\n"
    "Сначала выберите часовой пояс, чтобы напоминания приходили вовремя."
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


class Navigation:
    def __init__(self, app):
        self.app = app

    def local_now(self, zone: str) -> datetime:
        return self.app.clock().astimezone(ZoneInfo(zone))

    async def start(self, message: Message, state: FSMContext):
        await self.start_for_owner(message, state, message.from_user.id)

    async def start_for_owner(self, message, state, owner):
        await state.clear()
        saved = self.app.zone(owner)
        draft = {"onboarding": True, "suggested": saved or KRASNOYARSK}
        await forms.store_phase(state, draft, "onboard")
        await message.answer(WELCOME, reply_markup=ReplyKeyboardRemove())
        await self.show_zone_prompt(message, draft)

    async def show_zone_prompt(self, message, draft):
        zone = draft["suggested"]
        now = self.local_now(zone)
        offset = now.strftime("%z")
        label = ZONES.get(zone, zone)
        await message.answer(
            f"{label} · {now:%H:%M} (UTC{offset[:3]}:{offset[3:]})\n"
            "Использовать этот часовой пояс?",
            reply_markup=inline(
                [
                    [forms.flow_button(draft, "Да", "accept_zone")],
                    [
                        forms.flow_button(
                            draft, "Выбрать другой часовой пояс", "zones"
                        )
                    ],
                ]
            ),
        )

    async def onboarding_action(self, message, state, owner, draft, payload):
        if draft["phase"] == "onboard":
            if payload == ["zones"]:
                await self.choose_zone(message, state, draft)
            elif payload == ["accept_zone"]:
                name = draft["suggested"]
                saved = self.app.zone(owner)
                if saved is None:
                    self.app.set_zone(owner, name)
                elif saved != name:
                    return await self.start_for_owner(message, state, owner)
                await self.zone_saved(message, state, name)
        elif (
            len(payload) == 2 and payload[0] == "zone" and payload[1] in ZONES
        ):
            await self.save_zone(message, state, owner, payload[1])

    async def timezone_menu(self, message: Message, state: FSMContext):
        draft = (await state.get_data()).get("flow", {})
        if draft.get("onboarding"):
            await self.choose_zone(message, state, draft)
            return
        current = self.app.zone(message.from_user.id)
        if not current:
            await self.start(message, state)
            return
        await self.choose_zone(
            message,
            state,
            {
                "mode": "timezone",
                "suggested": current,
            },
        )

    async def choose_zone(self, message, state, draft):
        await forms.store_phase(state, draft, "zone")
        buttons = [
            forms.flow_button(draft, label, f"zone:{zone}")
            for zone, label in ZONES.items()
        ]
        rows = []
        for start in range(0, len(buttons), 2):
            end = start + 2
            rows.append(buttons[start:end])
        if draft.get("mode") == "timezone":
            rows.append([forms.flow_button(draft, "Отменить ввод", "abort")])
        name = draft["suggested"]
        current = self.local_now(name)
        offset = current.strftime("%z")
        await message.answer(
            f"{ZONES.get(name, name)} · {current:%H:%M} "
            f"(UTC{offset[:3]}:{offset[3:]})\n"
            "Выберите город или введите часовой пояс IANA, "
            "например Europe/Moscow.",
            reply_markup=inline(rows),
        )

    async def save_zone(self, message, state, owner, zone):
        try:
            tz = ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError):
            await message.answer(
                "Не удалось найти этот пояс. Проверьте название IANA."
            )
            return
        draft = (await state.get_data()).get("flow", {})
        saved = self.app.zone(owner)
        if not saved:
            self.app.set_zone(owner, tz.key)
        elif saved != tz.key:
            counts = self.app.zone_counts(owner)
            if any(counts.values()):
                draft.update(
                    zone=tz.key,
                    previous=saved,
                    counts=counts,
                    route=(
                        f"{ZONES.get(saved, saved)} → "
                        f"{ZONES.get(tz.key, tz.key)}"
                    ),
                    preview=zone_change.preview(
                        saved, tz.key, self.app.clock(), ZONES
                    ),
                )
                await zone_change.choose_strategy(message, state, draft)
                return
            self.app.change_zone(owner, tz.key, "instant")
        await self.zone_saved(message, state, tz.key)

    async def zone_action(self, message, state, owner, draft, payload):
        if payload == ["cancel"]:
            if draft.get("onboarding"):
                return await self.start_for_owner(message, state, owner)
            await state.clear()
            await message.answer(
                "Часовой пояс не изменён.", reply_markup=main_keyboard()
            )
        elif draft["phase"] == "zone_method":
            if (
                len(payload) == 2
                and payload[0] == "method"
                and payload[1] in zone_change.OPTIONS
            ):
                await zone_change.confirm_strategy(
                    message, state, draft, payload[1]
                )
        elif payload == ["back"]:
            await zone_change.choose_strategy(message, state, draft)
        elif payload == ["confirm"]:
            if self.app.zone(owner) != draft["previous"]:
                return await self.start_for_owner(message, state, owner)
            if self.app.zone_counts(owner) != draft["counts"]:
                return await self.save_zone(
                    message, state, owner, draft["zone"]
                )
            self.app.change_zone(owner, draft["zone"], draft["method"])
            await self.zone_saved(
                message, state, draft["zone"], draft["method"]
            )

    async def zone_saved(self, message, state, zone, method=None):
        await state.clear()
        current = self.local_now(zone).strftime("%H:%M")
        result = {
            "instant": "\nЗаписи переведены на местное время.",
            "local": "\nДаты и часы записей сохранены.",
        }.get(method, "")
        await message.answer(
            f"Часовой пояс сохранён. {ZONES.get(zone, zone)} · {current}."
            f"{result}",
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
            [
                ("Открытые", "tasks:open")
                if done
                else ("Выполненные", "tasks:done")
            ],
            [("Добавить дело", "new:task")],
        ]
        if not tasks:
            await message.answer(
                f"{title}\nСписок пуст.", reply_markup=inline(controls)
            )
            return
        items = task_items(tasks, local_now)
        await send_list(message, [(title, items)], controls)

    async def agenda(
        self, message, owner, day, local_now, today=False, kind=None
    ):
        day_text = day.isoformat()
        controls = [[("Выбрать дату", f"pick:{kind or 'all'}:{day_text}")]]
        task_sections = []
        if kind:
            controls.insert(0, [(ENTRY_ADD[kind], f"new:{kind}")])
            entries = [
                entry
                for entry in self.app.entries(owner, day_text)
                if entry["kind"] == kind
            ]
        else:
            data = self.app.agenda(owner, day_text, today=today)
            entries = data["entries"]
            task_sections = [
                ("Дела со сроком", task_items(data["tasks"], local_now)),
                (
                    "Просроченные дела",
                    task_items(data["overdue"], local_now),
                ),
            ]
        items = [
            (
                entry_caption(entry),
                (
                    button_text(entry_title(entry)),
                    f"entry:view:{entry_key(entry)}",
                ),
            )
            for entry in entries
        ]
        heading = SECTION_LABELS.get(kind, "Пары и мероприятия")
        if not items and not any(rows for _, rows in task_sections):
            await message.answer(
                f"{day_text}\nНа эту дату ничего не запланировано.",
                reply_markup=inline(controls),
            )
            return
        title = f"{day_text} · {heading}" if items else day_text
        section = (title, items or [("Нет пар и мероприятий.", None)])
        await send_list(message, [section, *task_sections], controls)
