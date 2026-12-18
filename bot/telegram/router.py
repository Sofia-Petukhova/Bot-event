from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from . import forms, zone_change
from .calendar import parse_day
from .navigation import Navigation
from .records import Records, parse_id
from .views import (
    ADD_BUTTONS,
    MAIN_BUTTONS,
    PLAN_BUTTON,
    RESTART_BUTTON,
    SECTION_LABELS,
    TIMEZONE_BUTTON,
    main_keyboard,
)
from .workflow import Workflow

MENU = {label for row in MAIN_BUTTONS for label in row}


class TelegramDialogs:
    def __init__(self, app):
        self.app = app
        self.navigation = Navigation(app)
        self.records = Records(app)
        self.workflow = Workflow(app, self.navigation, self.records)

    async def receive_message(self, message: Message, state: FSMContext):
        owner = message.from_user.id
        zone = self.app.zone(owner)
        draft = (await state.get_data()).get("flow", {})
        phase = draft.get("phase")
        value = message.text.strip() if message.text else ""
        if value == RESTART_BUTTON and phase != "field":
            await self.navigation.start(message, state)
            return
        if phase == "zone_method":
            await zone_change.choose_strategy(message, state, draft)
            return
        if phase == "zone_confirm":
            await zone_change.confirm_strategy(
                message, state, draft, draft["method"]
            )
            return
        if phase == "zone" and value not in MENU:
            await self.navigation.save_zone(message, state, owner, value)
            return
        if draft.get("onboarding"):
            if phase == "zone" or value == TIMEZONE_BUTTON:
                await self.navigation.choose_zone(message, state, draft)
            else:
                await self.navigation.show_zone_prompt(message, draft)
            return
        if not zone:
            await self.navigation.start(message, state)
            return
        local_now = self.navigation.local_now(zone)
        if phase == "field":
            await forms.accept_text(message, state, draft, value)
            return
        if phase == "browse" and value not in MENU:
            await self.workflow.selected_day(
                message, state, draft, owner, local_now, value
            )
            return
        await self.handle_menu(message, state, value, local_now, phase)

    async def handle_menu(self, message, state, value, local_now, phase):
        owner = message.from_user.id
        if value == TIMEZONE_BUTTON:
            await self.navigation.timezone_menu(message, state)
        elif value == "Сегодня":
            await state.clear()
            await self.navigation.agenda(
                message, owner, local_now.date(), local_now, today=True
            )
        elif value == PLAN_BUTTON:
            await self.navigation.calendar(
                message, state, {}, local_now.date()
            )
        elif value == "Дела":
            await state.clear()
            await self.navigation.task_list(message, owner, local_now)
        elif value in SECTION_LABELS.values():
            await state.clear()
            kind = next(
                kind
                for kind, title in SECTION_LABELS.items()
                if title == value
            )
            await self.navigation.agenda(
                message, owner, local_now.date(), local_now, kind=kind
            )
        else:
            description = (
                "Нажмите одну из кнопок под моим предыдущим сообщением."
                if phase
                else "Выберите раздел в меню."
            )
            await message.answer(description)

    async def receive_callback(
        self, callback: CallbackQuery, state: FSMContext
    ):
        result = None
        try:
            result = await self.dispatch_callback(callback, state)
        except (LookupError, ValueError) as error:
            result = (
                str(error)
                if isinstance(error, ValueError)
                else "Не могу найти запись. Откройте список заново."
            )
        finally:
            await callback.answer(result)

    async def dispatch_callback(self, callback, state):
        message = callback.message
        owner = callback.from_user.id
        action, *payload = (callback.data or "").split(":")
        if action == "noop":
            return None
        zone = self.app.zone(owner)
        draft = (await state.get_data()).get("flow", {})
        if draft.get("onboarding") and action != "f":
            return "Сначала выберите часовой пояс."
        if action == "done" and len(payload) == 1 and zone:
            if self.app.complete(owner, parse_id(payload[0])):
                return "✅ Выполнено"
            return 'Дела нет в списке открытых. Проверьте "Выполненные".'
        if not isinstance(message, Message):
            return "Откройте раздел заново и попробуйте еще раз."
        if action == "f" and len(payload) >= 2:
            if draft.get("token") != payload[0]:
                return (
                    "Эта кнопка уже не действует. "
                    "Продолжите с последнего шага."
                )
            return await self.route_flow(
                message, state, owner, zone, draft, payload[1:]
            )
        if not zone:
            return "Отправьте /start и выберите часовой пояс."
        local_now = self.navigation.local_now(zone)
        return await self.menu_callback(
            message, state, owner, local_now, action, payload
        )

    async def route_flow(self, message, state, owner, zone, draft, payload):
        if draft["phase"] in {"zone_method", "zone_confirm"}:
            return await self.navigation.zone_action(
                message, state, owner, draft, payload
            )
        if draft.get("onboarding"):
            return await self.navigation.onboarding_action(
                message, state, owner, draft, payload
            )
        return await self.workflow.flow_callback(
            message, state, owner, zone, draft, payload
        )

    async def menu_callback(
        self, message, state, owner, local_now, action, payload
    ):
        if action == "menu" and not payload:
            await state.clear()
            await message.answer("Главное меню", reply_markup=main_keyboard())
        elif (
            action == "new"
            and len(payload) in (1, 2)
            and payload[0] in ADD_BUTTONS
        ):
            day = parse_day(payload[1]) if len(payload) == 2 else None
            return await self.workflow.start_new(
                message, state, payload[0], day
            )
        elif action == "tasks" and payload in (["open"], ["done"]):
            await state.clear()
            await self.navigation.task_list(
                message, owner, local_now, done=payload[0] == "done"
            )
        elif (
            action == "task" and len(payload) == 2 and payload[1] in {"0", "1"}
        ):
            await state.clear()
            return await self.records.task_card(
                message,
                owner,
                local_now,
                parse_id(payload[0]),
                payload[1] == "1",
                edit=False,
                state=state,
            )
        elif action == "edit-task" and len(payload) == 1:
            return await self.records.task_card(
                message,
                owner,
                local_now,
                parse_id(payload[0]),
                False,
                edit=True,
                state=state,
            )
        elif (
            action == "pick"
            and len(payload) == 2
            and payload[0] in {"all", *SECTION_LABELS}
        ):
            kind = None if payload[0] == "all" else payload[0]
            await self.navigation.calendar(
                message, state, {"kind": kind}, parse_day(payload[1])
            )
        elif action == "entry" and len(payload) == 4:
            await state.clear()
            return await self.records.entry_action(
                message, state, owner, payload
            )
        return None


def build_router(app) -> Router:
    dialogs = TelegramDialogs(app)
    router = Router(name="personal-planner")
    router.message.filter(F.chat.type == ChatType.PRIVATE, F.from_user)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)
    router.message.register(dialogs.navigation.start, CommandStart())
    router.message.register(
        dialogs.navigation.timezone_menu, Command("timezone")
    )
    router.message.register(dialogs.receive_message)
    router.callback_query.register(dialogs.receive_callback)
    return router
