import asyncio
from datetime import date, datetime, timezone

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageText,
    SendMessage,
)
from aiogram.types import Message, Update


class RecordingBot(Bot):
    def __init__(self):
        super().__init__("123:TEST")
        self.requests = []

    async def __call__(self, method, request_timeout=None):
        self.requests.append(method)
        if isinstance(method, SendMessage):
            return Message(
                message_id=len(self.requests),
                date=1795276800,
                chat={"id": method.chat_id, "type": "private"},
                text=method.text,
            ).as_(self)
        return True


class Application:
    @staticmethod
    def clock():
        return datetime(2026, 11, 20, 20, 30, tzinfo=timezone.utc)

    def __init__(self):
        self.zones = {12: "Europe/Moscow"}
        self.saved_tasks = []
        self.saved_entries = []
        self.completed = []
        self.moved = []
        self.cancelled = []
        self.edited = []
        self.agenda_days = []
        self.entry = {
            "id": 7,
            "kind": "class",
            "title": "Алгебра",
            "day": "2026-11-28",
            "original_day": "2026-11-27",
            "start": "10:00",
            "end": "11:30",
            "room": None,
            "teacher": None,
            "lesson_type": "Семинар",
            "place": None,
            "note": None,
            "period": "biweekly",
            "until": None,
        }

    def zone(self, owner):
        return self.zones.get(owner)

    def set_zone(self, owner, tz):
        self.zones[owner] = tz

    def save_task(
        self, owner, title, due_date=None, due_time=None, task_id=None
    ):
        self.saved_tasks.append((owner, title, due_date, due_time, task_id))
        return 42

    def tasks(self, owner, done=False):
        if owner != 12 or done:
            return []
        return [
            {
                "id": 5,
                "title": "Отчет",
                "due_date": None,
                "due_time": None,
                "done": False,
                "urgency": "none",
            },
        ]

    def task(self, owner, task_id, done=False):
        return next(
            (row for row in self.tasks(owner, done) if row["id"] == task_id),
            None,
        )

    def complete(self, owner, task_id):
        self.completed.append((owner, task_id))
        return True

    def save_entry(self, owner, **fields):
        self.saved_entries.append((owner, fields))
        return 7

    def edit_entry(self, owner, entry_id, fields, *, original_day=None):
        self.edited.append((owner, entry_id, fields))

    def move(self, owner, entry_id, original_day, new_day, new_start, scope):
        self.moved.append(
            (owner, entry_id, original_day, new_day, new_start, scope)
        )

    def cancel(self, owner, entry_id, original_day, scope):
        self.cancelled.append((owner, entry_id, original_day, scope))

    def entries(self, owner, day):
        if owner == 12 and day == self.entry["day"]:
            return [self.entry]
        return []

    def agenda(self, owner, day, today=False):
        self.agenda_days.append((owner, day, today))
        tasks = []
        if owner == 12 and day == "2026-11-21":
            tasks.append(
                {
                    "id": 9,
                    "title": "Курсовая",
                    "due_date": day,
                    "due_time": None,
                    "done": True,
                    "urgency": "none",
                }
            )
        return {
            "entries": self.entries(owner, day),
            "tasks": tasks,
            "overdue": [],
        }


class Chat:
    def __init__(self, app, owner=12):
        from bot.telegram import build_router

        self.app = app
        self.owner = owner
        self.bot = RecordingBot()
        self.dispatcher = Dispatcher(events_isolation=SimpleEventIsolation())
        self.dispatcher.include_router(build_router(app))
        self.update_id = 0

    @property
    def messages(self):
        return [
            request
            for request in self.bot.requests
            if isinstance(request, (SendMessage, EditMessageText))
        ]

    def button(self, label):
        keyboard = self.messages[-1].reply_markup.inline_keyboard
        return next(
            button.callback_data
            for row in keyboard
            for button in row
            if button.text == label
        )

    def labels(self):
        return [
            button.text
            for row in self.messages[-1].reply_markup.inline_keyboard
            for button in row
        ]

    async def send(self, text):
        await self.update(text=text)

    async def press(self, label):
        await self.update(callback=self.button(label))

    async def update(
        self,
        text=None,
        callback=None,
        *,
        message_date=1795276800,
        chat_type="private",
    ):
        self.update_id += 1
        user = {"id": self.owner, "is_bot": False, "first_name": "Студент"}
        message = {
            "message_id": self.update_id,
            "date": message_date,
            "chat": {"id": self.owner, "type": chat_type},
        }
        update = {"update_id": self.update_id}
        if callback is None:
            update["message"] = {**message, "from": user, "text": text}
        else:
            update["callback_query"] = {
                "id": str(self.update_id),
                "from": user,
                "chat_instance": "chat",
                "message": message,
                "data": callback,
            }
        await self.dispatcher.feed_update(
            self.bot, Update.model_validate(update)
        )


def test_onboarding_persists_iana_zone_and_today_uses_it():
    async def scenario():
        app = Application()
        chat = Chat(app, owner=66)
        await chat.send("/start")
        greeting, question = chat.messages
        assert greeting.reply_markup.remove_keyboard
        for label in (
            "Сегодня",
            "Запланировать",
            "Расписание пар",
            "Дела",
            "Мероприятия",
            "Часовой пояс",
            "Начать заново",
        ):
            assert label in greeting.text
        assert "Красноярск" in question.text
        assert "03:30" in chat.messages[-1].text
        await chat.press("Выбрать другой часовой пояс")
        old_city = chat.button("Москва")
        await chat.send("invalid")
        assert 66 not in app.zones
        assert "Europe/Moscow" in chat.messages[-1].text
        assert chat.button("Москва") != old_city
        await chat.send("Asia/Vladivostok")
        assert app.zones[66] == "Asia/Vladivostok"
        await chat.send("/start")
        assert "Владивосток" in chat.messages[-1].text
        await chat.press("Да")
        await chat.send("Сегодня")
        assert app.agenda_days == [(66, "2026-11-21", True)]

    asyncio.run(scenario())


def test_long_invalid_zone_keeps_profile_and_city_buttons():
    async def scenario():
        chat = Chat(Application())
        await chat.send("/timezone")
        for value in ("a" * 4096, "a/" * 1900 + "x"):
            await chat.send(value)
            assert "Europe/Moscow" in chat.messages[-1].text
            assert chat.app.zone(12) == "Europe/Moscow"
        await chat.press("Москва")
        assert "сохранен" in chat.messages[-1].text

    asyncio.run(scenario())


def test_invalid_input_repeats_current_controls():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Расписание пар")
        await chat.press("Добавить пару")
        await chat.send("А" * 181)
        assert chat.button("Главное меню")
        for value in ("Физика", "2030-01-02", "09:00", "10:30"):
            await chat.send(value)
        old_period = chat.button("Один раз")
        await chat.send("Каждый день")
        assert chat.button("Один раз") != old_period
        await chat.update(callback=old_period)
        assert "не действует" in chat.bot.requests[-1].text
        await chat.press("Один раз")
        await chat.send("Б" * 181)
        await chat.press("Пропустить")
        await chat.press("Пропустить")
        await chat.send("Лекция")
        await chat.press("Лекция")
        assert "Физика" in chat.messages[-1].text
        assert "Лекция" in chat.messages[-1].text

    asyncio.run(scenario())


def test_zone_choice_and_confirmation_repeat_after_text(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        app = build_app(tmp_path / "zone.db")
        app.set_zone(12, "Europe/Moscow")
        app.save_task(12, "Созвон", "2030-01-02", "10:00")
        chat = Chat(app)
        await chat.send("/timezone")
        await chat.send("Mars/City")
        await chat.press("Красноярск")
        await chat.send("Сегодня")
        await chat.press("✈️ Я в поездке")
        confirm = chat.button("Подтвердить")
        await chat.send("Да")
        assert chat.button("Подтвердить") != confirm
        await chat.update(callback=confirm)
        assert "не действует" in chat.bot.requests[-1].text
        await chat.press("Главное меню")
        assert app.zone(12) == "Europe/Moscow"
        assert app.tasks(12)[0]["due_time"] == "10:00"

    asyncio.run(scenario())


def test_restart_blocks_menu_and_old_callbacks_until_zone_choice(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        app = build_app(tmp_path / "restart.db")
        app.set_zone(12, "Europe/Moscow")
        task = app.save_task(12, "Отчет", "2030-01-02", "10:00")
        chat = Chat(app)
        await chat.send("Дела")
        old_add = chat.button("Добавить дело")
        old_menu = chat.button("Главное меню")
        await chat.send("/start")
        assert chat.messages[-2].reply_markup.remove_keyboard
        assert "Москва" in chat.messages[-1].text
        old_yes = chat.button("Да")
        for action in (old_add, old_menu, f"done:{task}", "tasks:open"):
            await chat.update(callback=action)
            assert "часовой пояс" in chat.bot.requests[-1].text
        assert app.tasks(12)[0]["id"] == task
        for text in ("Дела", "Сегодня", "Запланировать", "Расписание пар"):
            await chat.send(text)
            assert "часовой пояс" in chat.messages[-1].text
        await chat.send("/timezone")
        await chat.update(callback=old_yes)
        assert "не действует" in chat.bot.requests[-1].text
        await chat.press("Красноярск")
        assert app.zone(12) == "Europe/Moscow"
        prompt = chat.messages[-1]
        assert prompt.parse_mode == "HTML"
        assert "Москва → Красноярск (+4 часа)" in prompt.text
        assert "в 14:00" in prompt.text
        assert "за час придет в 13:00" in prompt.text
        assert "за час придет в 09:00" in prompt.text
        assert "В каждом случае новые записи" in prompt.text
        assert "У дел без точного времени дата не изменится" in prompt.text
        assert "накануне и в указанный день в 09:00" in prompt.text
        await chat.press("✈️ Я в поездке")
        assert "Открытые дела со сроком - 1" in chat.messages[-1].text
        assert "повторений" not in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.zone(12) == "Asia/Krasnoyarsk"
        assert app.tasks(12)[0]["due_time"] == "14:00"
        assert chat.messages[-1].reply_markup.keyboard
        await chat.send("Дела")
        assert "Отчет" in chat.messages[-1].text

    asyncio.run(scenario())


def test_menu_labels_are_valid_titles_and_cancel_restores_navigation():
    async def scenario():
        app = Application()
        chat = Chat(app)
        for label in (
            "Сегодня",
            "Дела",
            "Расписание пар",
            "Мероприятия",
            "Запланировать",
            "Часовой пояс",
            "Начать заново",
        ):
            await chat.send("Дела")
            await chat.press("Добавить дело")
            await chat.send(label)
            assert "К какому дню" in chat.messages[-1].text
            await chat.press("Пропустить")
            await chat.press("Подтвердить")
            assert app.saved_tasks[-1][1] == label
        await chat.send("Расписание пар")
        await chat.press("Добавить пару")
        await chat.send("Расписание пар")
        await chat.press("Главное меню")
        await chat.send("Сегодня")
        assert app.agenda_days[-1][-1] is True

    asyncio.run(scenario())


def test_timezone_button_after_onboarding_and_from_calendar(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        app = build_app(tmp_path / "buttons.db")
        chat = Chat(app)
        await chat.send("/start")
        await chat.press("Да")
        keyboard = chat.messages[-1].reply_markup.keyboard
        assert [button.text for button in keyboard[0]] == [
            "Сегодня",
            "Запланировать",
        ]
        assert [button.text for button in keyboard[1]] == [
            "Расписание пар",
            "Дела",
        ]
        row = keyboard[2]
        assert [button.text for button in row] == [
            "Мероприятия",
            "Часовой пояс",
        ]
        await chat.send(row[1].text)
        await chat.press("Москва")
        assert app.zone(12) == "Europe/Moscow"
        await chat.send("Запланировать")
        await chat.send("Часовой пояс")
        await chat.press("Главное меню")
        assert app.zone(12) == "Europe/Moscow"
        await chat.send("/start")
        await chat.press("Да")
        assert chat.messages[-1].reply_markup.keyboard == keyboard

    asyncio.run(scenario())


def test_restart_button_reopens_welcome_and_preserves_tasks(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        app = build_app(tmp_path / "restart_button.db")
        app.set_zone(12, "Europe/Moscow")
        app.save_task(12, "Созвон", "2030-01-02", "10:00")
        before = app.tasks(12)
        chat = Chat(app)
        await chat.send("/start")
        greeting = chat.messages[-2].text
        await chat.press("Да")
        keyboard = chat.messages[-1].reply_markup.keyboard
        assert [button.text for button in keyboard[-1]] == ["Начать заново"]
        await chat.send("Часовой пояс")
        await chat.press("Красноярск")
        await chat.press("✈️ Я в поездке")
        old_confirm = chat.button("Подтвердить")
        await chat.send(keyboard[-1][0].text)
        assert chat.messages[-2].text == greeting
        assert chat.messages[-2].reply_markup.remove_keyboard
        assert "Москва" in chat.messages[-1].text
        await chat.update(callback=old_confirm)
        assert "не действует" in chat.bot.requests[-1].text
        await chat.press("Да")
        assert app.zone(12) == "Europe/Moscow"
        assert app.tasks(12) == before
        assert chat.messages[-1].reply_markup.keyboard == keyboard

    asyncio.run(scenario())


def test_timezone_change_requires_fresh_confirmation(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        app = build_app(tmp_path / "profile.db")
        app.set_zone(12, "UTC")
        app.save_entry(
            12, "event", "Планерка", "2030-01-02", "10:00", "weekly"
        )
        chat = Chat(app)
        await chat.send("/timezone")
        assert "город" in chat.messages[-1].text
        await chat.press("Москва")
        assert app.zone(12) == "UTC"
        await chat.press("✈️ Я в поездке")
        assert (
            "Если пара или мероприятие повторяется, время изменится "
            "сразу для всех повторений."
        ) in chat.messages[-1].text
        old = chat.button("Подтвердить")
        await chat.press("Назад")
        await chat.press("Главное меню")
        await chat.update(callback=old)
        assert app.zone(12) == "UTC"
        await chat.send("/timezone")
        await chat.send("Europe/Moscow")
        await chat.press("🕐 Я ошибся с часовым поясом")
        assert "Мероприятия - 1" in chat.messages[-1].text
        assert (
            "время останется прежним для всех повторений."
        ) in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.zone(12) == "Europe/Moscow"
        assert app.entries(12, "2030-01-02")[0]["start"] == "10:00"
        await chat.send("Часовой пояс")
        await chat.press("Москва")
        assert chat.messages[-1].reply_markup.keyboard

    asyncio.run(scenario())


def test_main_menu_from_task_lists_and_cards(tmp_path):
    from bot.bootstrap import build_app
    from bot.telegram.views import main_keyboard

    async def scenario():
        app = build_app(tmp_path / "menu.db")
        app.set_zone(12, "Asia/Krasnoyarsk")
        chat = Chat(app)

        async def return_from_tasks(*buttons):
            await chat.send("Дела")
            for label in buttons:
                await chat.press(label)
            before = len(chat.messages)
            await chat.press("Главное меню")
            assert len(chat.messages) == before + 1
            assert chat.messages[-1].reply_markup == main_keyboard()
            assert app.zone(12) == "Asia/Krasnoyarsk"

        await return_from_tasks()
        await return_from_tasks("Выполненные")
        app.save_task(12, "Проект")
        app.complete(12, app.save_task(12, "Отчет"))
        await return_from_tasks("Выполненные", "Открытые")
        await return_from_tasks("Выполненные")
        await return_from_tasks("Проект")
        await return_from_tasks("Выполненные", "Отчет")
        assert [t["title"] for t in app.tasks(12)] == ["Проект"]
        assert [t["title"] for t in app.tasks(12, done=True)] == ["Отчет"]

    asyncio.run(scenario())


def test_main_menu_from_sections_days_and_entry_cards(tmp_path):
    from bot.bootstrap import build_app
    from bot.telegram.views import main_keyboard

    async def scenario():
        now = datetime(2027, 1, 21, 6, tzinfo=timezone.utc)
        app = build_app(tmp_path / "sections.db", clock=lambda: now)
        app.set_zone(12, "Europe/Moscow")
        chat = Chat(app)

        async def home():
            assert chat.labels().count("Главное меню") == 1
            await chat.press("Главное меню")
            assert chat.messages[-1].reply_markup == main_keyboard()

        for section in ("Сегодня", "Расписание пар", "Мероприятия"):
            await chat.send(section)
            await home()
        for section, kind, title in (
            ("Расписание пар", "class", "Физика"),
            ("Мероприятия", "event", "Клуб"),
        ):
            app.save_entry(
                12,
                kind,
                title,
                "2027-01-21",
                "10:00",
                "weekly",
                end="11:30" if kind == "class" else None,
            )
            await chat.send(section)
            await chat.press("Запланировать")
            await chat.press("21")
            assert "Выбрать другую дату" in chat.labels()
            await home()
            await chat.send("Сегодня")
            await chat.press(title)
            await home()
            await chat.send(section)
            await chat.press(title)
            await chat.press("Перенести")
            await home()
        assert len(app.entries(12, "2027-01-21")) == 2

    asyncio.run(scenario())


def test_calendar_close_keeps_draft_but_main_menu_discards_it():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Запланировать")
        assert "Закрыть" not in chat.labels()
        await chat.press("Главное меню")
        assert chat.messages[-1].reply_markup.keyboard
        await chat.send("Запланировать")
        await chat.send("32/13")
        assert "Закрыть" not in chat.labels()
        await chat.press("Главное меню")
        assert chat.messages[-1].reply_markup.keyboard

        await chat.send("Дела")
        await chat.press("Добавить дело")
        await chat.send("Проект")
        await chat.press("Открыть календарь")
        old_exit = chat.button("Главное меню")
        await chat.press("Закрыть")
        assert "К какому дню" in chat.messages[-1].text
        await chat.update(callback=old_exit)
        assert "не действует" in chat.bot.requests[-1].text
        await chat.send("2027-01-21")
        await chat.press("Пропустить")
        await chat.press("Исправить")
        await chat.press("К карточке")
        assert "Проект" in chat.messages[-1].text
        await chat.press("Исправить")
        await chat.press("Дата")
        await chat.press("Открыть календарь")
        day = chat.button("21")
        await chat.press("Главное меню")
        assert chat.messages[-1].reply_markup.keyboard
        await chat.update(callback=day)
        assert "не действует" in chat.bot.requests[-1].text
        assert chat.app.saved_tasks == []

    asyncio.run(scenario())


def test_zone_cancel_returns_to_start_only_during_onboarding(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        app = build_app(tmp_path / "onboarding.db")
        app.set_zone(12, "Europe/Moscow")
        app.save_task(12, "Консультация", "2030-01-02", "10:00")
        chat = Chat(app)
        await chat.send("/start")
        await chat.press("Выбрать другой часовой пояс")
        assert "Главное меню" not in chat.labels()
        await chat.press("Красноярск")
        assert "Главное меню" not in chat.labels()
        await chat.press("✈️ Я в поездке")
        assert "Главное меню" not in chat.labels()
        await chat.press("Отмена")
        assert "Использовать" in chat.messages[-1].text
        await chat.press("Да")
        await chat.send("Часовой пояс")
        await chat.press("Красноярск")
        await chat.press("✈️ Я в поездке")
        await chat.press("Назад")
        assert "Отмена" not in chat.labels()
        await chat.press("Главное меню")
        assert chat.messages[-1].reply_markup.keyboard
        assert app.zone(12) == "Europe/Moscow"
        assert app.tasks(12)[0]["due_time"] == "10:00"

    asyncio.run(scenario())


def test_today_add_task_asks_once_and_uses_today():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Сегодня")
        count = len(chat.messages)
        await chat.press("Добавить дело")
        assert len(chat.messages) == count + 1
        assert chat.messages[-1].text == "Введите название дела."
        assert chat.button("Главное меню")
        await chat.send("ДДТ")
        assert "время" in chat.messages[-1].text
        await chat.send("16:30")
        await chat.press("Подтвердить")
        assert app.saved_tasks == [(12, "ДДТ", "2026-11-20", "16:30", None)]

    asyncio.run(scenario())


def test_add_task_sends_one_prompt_with_menu_without_edits():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Дела")
        start = len(chat.bot.requests)
        await chat.press("Добавить дело")
        requests = chat.bot.requests[start:]
        assert [type(r) for r in requests] == [
            SendMessage,
            AnswerCallbackQuery,
        ]
        assert requests[0].text == "Введите название дела."
        assert requests[0].reply_markup.inline_keyboard[0][0].text == (
            "Главное меню"
        )
        await chat.press("Главное меню")
        assert chat.messages[-1].reply_markup.keyboard
        assert chat.messages[-1].reply_markup.one_time_keyboard

    asyncio.run(scenario())


def test_repeated_add_from_calendar_keeps_selected_day_and_title():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Запланировать")
        await chat.send("2027-01-21")
        add = chat.button("Добавить дело")
        count = len(chat.messages)
        await asyncio.gather(*(chat.update(callback=add) for _ in range(3)))
        prompts = chat.messages[count:]
        assert len(prompts) == 1
        assert "название" in prompts[0].text
        assert "уже" in chat.bot.requests[-1].text
        await chat.send("ДДТ")
        assert "время" in chat.messages[-1].text
        skip = chat.button("Пропустить")
        await chat.update(callback=add)
        assert chat.button("Пропустить") == skip
        await chat.send("15:30")
        confirm = chat.button("Подтвердить")
        await chat.update(callback=add)
        assert chat.button("Подтвердить") == confirm
        await chat.press("Подтвердить")
        assert app.saved_tasks == [(12, "ДДТ", "2027-01-21", "15:30", None)]

    asyncio.run(scenario())


def test_repeated_add_keeps_menu_button_and_allows_next_record():
    async def scenario():
        chat = Chat(Application())
        for section, label in (
            ("Дела", "Добавить дело"),
            ("Расписание пар", "Добавить пару"),
            ("Мероприятия", "Добавить мероприятие"),
        ):
            await chat.send(section)
            add = chat.button(label)
            before = len(chat.messages)
            await chat.update(callback=add)
            assert len(chat.messages) == before + 1
            menu = chat.button("Главное меню")
            count = len(chat.messages)
            await chat.update(callback=add)
            assert len(chat.messages) == count
            assert chat.button("Главное меню") == menu
            await chat.press("Главное меню")
            await chat.update(callback=add)
            assert chat.button("Главное меню") != menu
            await chat.press("Главное меню")

    asyncio.run(scenario())


def test_task_review_correction_and_concurrent_confirmation():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Дела")
        await chat.press("Добавить дело")
        await chat.send("Черновик")
        await chat.send("2026-11-21")
        await chat.press("Пропустить")
        await chat.press("Исправить")
        await chat.press("Название")
        await chat.send("Курсовая")
        assert not app.saved_tasks
        assert "Курсовая" in chat.messages[-1].text
        confirm = chat.button("Подтвердить")
        await asyncio.gather(
            chat.update(callback=confirm), chat.update(callback=confirm)
        )
        assert app.saved_tasks == [(12, "Курсовая", "2026-11-21", None, None)]
        await chat.update(callback="done:42")
        assert app.completed == [(12, 42)]
        assert isinstance(chat.bot.requests[-1], AnswerCallbackQuery)

    asyncio.run(scenario())


def test_edit_task_adds_an_exact_deadline():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Дела")
        await chat.press("Отчет")
        await chat.press("Изменить")
        await chat.press("Дата")
        await chat.send("2026-11-23")
        await chat.press("Исправить")
        await chat.press("Время")
        await chat.send("14:30")
        await chat.press("Подтвердить")
        assert app.saved_tasks == [(12, "Отчет", "2026-11-23", "14:30", 5)]

    asyncio.run(scenario())


def test_class_creation_preserves_custom_lesson_type_and_optional_fields():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Расписание пар")
        await chat.press("Добавить пару")
        for value in ("Алгебра", "2026-11-27", "10:00", "10:00", "11:30"):
            await chat.send(value)
        await chat.press("Раз в две недели")
        await chat.press("Пропустить")
        await chat.press("Пропустить")
        await chat.press("Пропустить")
        await chat.press("Другое")
        await chat.send("Консультация")
        assert "Консультация" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.saved_entries == [
            (
                12,
                {
                    "kind": "class",
                    "title": "Алгебра",
                    "day": "2026-11-27",
                    "start": "10:00",
                    "end": "11:30",
                    "period": "biweekly",
                    "until": None,
                    "room": None,
                    "teacher": None,
                    "lesson_type": "Консультация",
                },
            )
        ]

    asyncio.run(scenario())


def test_plan_today_then_add_to_the_same_day_again(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        now = datetime(2026, 12, 17, 21, 47, tzinfo=timezone.utc)
        app = build_app(tmp_path / "calendar.db", clock=lambda: now)
        app.set_zone(12, "Asia/Krasnoyarsk")
        chat = Chat(app)
        await chat.send("Запланировать")
        await chat.press("18")
        assert "2026-12-18" in chat.messages[-1].text
        assert "ничего не запланировано" in chat.messages[-1].text
        await chat.press("Добавить дело")
        await chat.send("Сдать отчет")
        assert "К какому времени" in chat.messages[-1].text
        await chat.press("Пропустить")
        assert "2026-12-18" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.tasks(12)[0]["due_date"] == "2026-12-18"

        await chat.send("Сегодня")
        assert "Сдать отчет" in chat.messages[-1].text
        await chat.press("Добавить мероприятие")
        await chat.send("Консультация")
        await chat.send("13:00")
        await chat.press("Один раз")
        await chat.press("Пропустить")
        await chat.press("Пропустить")
        await chat.press("Подтвердить")
        assert app.entries(12, "2026-12-18")[0]["title"] == "Консультация"

    asyncio.run(scenario())


def test_plan_another_day_and_correct_prefilled_date():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Запланировать")
        await chat.send("2026-11-25")
        await chat.press("Выбрать другую дату")
        await chat.press("Месяц ›")
        await chat.press("3")
        await chat.press("Добавить пару")
        await chat.send("Физика")
        await chat.send("10:00")
        await chat.send("11:30")
        await chat.press("Один раз")
        for _ in range(3):
            await chat.press("Пропустить")
        assert "2026-12-03" in chat.messages[-1].text
        await chat.press("Исправить")
        await chat.press("Дата")
        await chat.send("2026-12-04")
        await chat.press("Подтвердить")
        assert chat.app.saved_entries[0][1]["day"] == "2026-12-04"

    asyncio.run(scenario())


def test_section_calendar_uses_typed_date_for_new_event():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Мероприятия")
        await chat.press("Запланировать")
        await chat.send("2027-01-09")
        await chat.press("Добавить мероприятие")
        await chat.send("Встреча")
        assert "время начала" in chat.messages[-1].text
        await chat.send("12:30")
        for _ in range(3):
            await chat.press("Пропустить")
        await chat.press("Подтвердить")
        assert chat.app.saved_entries[0][1]["day"] == "2027-01-09"

    asyncio.run(scenario())


def test_calendar_opens_completed_tasks_and_recurring_occurrence_actions():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Запланировать")
        await chat.send("2026-11-21")
        assert "✅ Курсовая" in chat.messages[-1].text
        assert "Выполнено" in chat.messages[-1].text
        await chat.send("Запланировать")
        await chat.send("2026-11-28")
        await chat.press("Алгебра · Семинар")
        await chat.press("Перенести")
        await chat.press("Только эту пару")
        await chat.send("2026-12-02")
        await chat.send("12:30")
        await chat.press("Подтвердить")
        assert app.moved == [
            (12, 7, "2026-11-27", "2026-12-02", "12:30", "one")
        ]
        await chat.send("Запланировать")
        await chat.send("2026-11-28")
        await chat.press("Алгебра · Семинар")
        await chat.press("Отменить пару")
        await chat.press("Эту и все следующие")
        await chat.press("Подтвердить")
        assert app.cancelled == [(12, 7, "2026-11-27", "following")]

    asyncio.run(scenario())


def test_calendar_month_buttons_and_confirmed_recurring_event_moves(tmp_path):
    from bot.main import build_app

    async def scenario():
        app = build_app(
            tmp_path / "planner.sqlite3",
            clock=lambda: datetime(2026, 11, 21, 8, tzinfo=timezone.utc),
        )
        app.set_zone(12, "Europe/Moscow")
        chat = Chat(app)
        await chat.send("Мероприятия")
        await chat.press("Добавить мероприятие")
        await chat.send("Клуб")
        await chat.press("Открыть календарь")
        await chat.press("Месяц ›")
        await chat.press("1")
        await chat.send("15:30")
        await chat.press("Каждую неделю")
        await chat.send("2026-12-15")
        await chat.send("Библиотека")
        await chat.press("Пропустить")
        assert "Повторять до 2026-12-15 включительно" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.entries(12, "2026-12-15")[0]["place"] == "Библиотека"

        await chat.send("Запланировать")
        await chat.send("2026-12-08")
        await chat.press("Клуб")
        await chat.press("Перенести")
        assert "Какие мероприятия перенести?" in chat.messages[-1].text
        assert "Только это мероприятие" in chat.labels()
        await chat.press("Это и все следующие")
        await chat.send("2026-12-09")
        await chat.send("16:00")
        assert "Это и все следующие" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert "Мероприятия перенесены" in chat.messages[-1].text
        assert app.entries(12, "2026-12-01")[0]["start"] == "15:30"
        assert app.entries(12, "2026-12-08") == []
        assert app.entries(12, "2026-12-09")[0]["start"] == "16:00"
        await chat.send("Запланировать")
        await chat.send("2026-12-09")
        await chat.press("Клуб")
        await chat.press("Отменить мероприятие")
        assert "Какие мероприятия отменить?" in chat.messages[-1].text
        await chat.press("Только это мероприятие")
        assert "Только это мероприятие" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert chat.messages[-1].text == "Мероприятие отменено."
        assert app.entries(12, "2026-12-09") == []

    asyncio.run(scenario())


def test_class_end_is_updated_through_the_card(tmp_path):
    from bot.main import build_app

    async def scenario():
        app = build_app(
            tmp_path / "planner.sqlite3",
            clock=lambda: datetime(2026, 11, 21, 8, tzinfo=timezone.utc),
        )
        app.set_zone(12, "Europe/Moscow")
        app.save_entry(
            12, "class", "Алгебра", "2026-11-21", "10:00", end="11:00"
        )
        chat = Chat(app)
        await chat.send("Расписание пар")
        assert "Расписание пар" in chat.messages[-1].text
        await chat.press("Запланировать")
        await chat.send("2026-11-21")
        assert "Расписание пар" in chat.messages[-1].text
        await chat.press("Алгебра")
        await chat.press("Изменить")
        await chat.press("Время окончания")
        await chat.send("11:30")
        await chat.press("Подтвердить")
        assert app.entries(12, "2026-11-21")[0]["end"] == "11:30"

    asyncio.run(scenario())


def test_cancelled_task_card_cannot_be_saved_later():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Дела")
        await chat.press("Добавить дело")
        await chat.send("Черновик")
        await chat.press("Пропустить")
        confirm = chat.button("Подтвердить")
        await chat.press("Главное меню")
        await chat.update(callback=confirm)
        assert app.saved_tasks == []

    asyncio.run(scenario())


def test_done_reminder_works_if_old_message_became_inaccessible():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.update(callback="done:5", message_date=0)
        assert app.completed == [(12, 5)]
        assert chat.bot.requests[-1].text == "✅ Выполнено"

    asyncio.run(scenario())


def test_done_callback_rejects_missing_or_completed_task(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        app = build_app(tmp_path / "done.db")
        app.set_zone(12, "UTC")
        task = app.save_task(12, "Сдать работу")
        chat = Chat(app)
        await chat.update(callback=f"done:{task}")
        assert chat.bot.requests[-1].text == "✅ Выполнено"
        for key in (task, task + 1):
            await chat.update(callback=f"done:{key}")
            assert "Выполненные" in chat.bot.requests[-1].text

    asyncio.run(scenario())


def test_task_indicators_across_lists_cards_and_zone_changes(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        now = datetime(2027, 1, 13, 7, tzinfo=timezone.utc)
        app = build_app(tmp_path / "colors.db", lambda: now)
        app.set_zone(12, "Europe/Moscow")
        app.save_task(12, "Курсовая", "2027-01-21", "10:00")
        app.save_task(12, "Практика", "2027-01-20", "10:00")
        app.save_task(12, "План", "2027-01-14", "10:00")
        app.save_task(12, "Отчет", "2027-01-13", "10:01")
        app.save_task(12, "Тест", "2027-01-13", "10:00")
        app.save_task(12, "Книги")
        chat = Chat(app)
        await chat.send("Дела")
        text = chat.messages[-1].text
        assert "🟢 Курсовая · 2027-01-21 10:00 · Осталось 8 дн." in text
        assert "🟡 Практика · 2027-01-20 10:00 · Осталось 7 дн." in text
        assert "🟡 План · 2027-01-14 10:00 · Осталось 1 дн." in text
        assert "🟠 Отчет · 2027-01-13 10:01 · Осталось 1 мин" in text
        assert "🔴 Тест · 2027-01-13 10:00 · Просрочено" in text
        assert "⚪ Книги · Без срока" in text
        await chat.send("Сегодня")
        assert "🔴 Тест" in chat.messages[-1].text
        assert "🟠 Отчет" in chat.messages[-1].text
        app.change_zone(12, "Asia/Krasnoyarsk", "instant")
        await chat.send("Дела")
        await chat.press("Курсовая")
        assert chat.messages[-1].text == (
            "🟢 Курсовая · 2027-01-21 14:00 · Осталось 8 дн."
        )
        await chat.press("Готово")
        await chat.send("Дела")
        await chat.press("Выполненные")
        assert "✅ Курсовая" in chat.messages[-1].text
        assert "Осталось" not in chat.messages[-1].text

    asyncio.run(scenario())


def test_date_only_caption_counts_up_to_next_midnight(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        now = datetime(2026, 12, 17, 20, tzinfo=timezone.utc)
        app = build_app(tmp_path / "due.db", lambda: now)
        app.set_zone(12, "Europe/Moscow")
        app.save_task(12, "Сдать работу", "2026-12-17")
        chat = Chat(app)
        await chat.send("Дела")
        assert "🟠 Сдать работу" in chat.messages[-1].text
        assert "Осталось 1 ч" in chat.messages[-1].text

    asyncio.run(scenario())


def test_edit_end_uses_start_of_moved_occurrence(tmp_path):
    from bot.main import build_app

    async def scenario():
        app = build_app(
            tmp_path / "planner.sqlite3",
            clock=lambda: datetime(2026, 11, 21, 8, tzinfo=timezone.utc),
        )
        app.set_zone(12, "Europe/Moscow")
        entry_id = app.save_entry(
            12,
            "class",
            "Алгебра",
            "2026-11-21",
            "10:00",
            "weekly",
            end="11:00",
        )
        app.move(12, entry_id, "2026-11-21", "2026-11-21", "14:00", "one")
        chat = Chat(app)
        await chat.send("Расписание пар")
        await chat.press("Алгебра")
        await chat.press("Изменить")
        await chat.press("Время окончания")
        await chat.send("15:30")
        await chat.press("Подтвердить")
        assert app.entries(12, "2026-11-21")[0]["end"] == "15:30"
        assert app.entries(12, "2026-11-28")[0]["end"] == "11:30"

    asyncio.run(scenario())


def test_edit_review_explains_series_scope_for_title():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Запланировать")
        await chat.send("2026-11-28")
        await chat.press("Алгебра · Семинар")
        await chat.press("Изменить")
        await chat.press("Название")
        await chat.send("Линейная алгебра")
        assert "все повторы этой пары" in chat.messages[-1].text
        assert (
            "до и после нее редактируются отдельно" in chat.messages[-1].text
        )
        await chat.press("Подтвердить")
        assert app.edited == [(12, 7, {"title": "Линейная алгебра"})]

    asyncio.run(scenario())


def test_start_restores_main_menu_and_invalidates_title_entry():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Дела")
        await chat.press("Добавить дело")
        previous_abort = chat.button("Главное меню")
        await chat.send("/start")
        await chat.press("Да")
        assert chat.messages[-1].reply_markup.keyboard
        await chat.send("Сегодня")
        assert app.agenda_days[0][2] is True
        await chat.update(callback=previous_abort)
        assert "Эта кнопка уже не действует." in chat.bot.requests[-1].text
        assert app.saved_tasks == []

    asyncio.run(scenario())


def test_changing_first_day_past_until_requests_new_until():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Мероприятия")
        await chat.press("Добавить мероприятие")
        for value in ("Клуб", "2026-12-01", "15:30"):
            await chat.send(value)
        await chat.press("Каждую неделю")
        await chat.send("2026-12-15")
        await chat.press("Пропустить")
        await chat.press("Пропустить")
        await chat.press("Исправить")
        await chat.press("Дата")
        await chat.send("2026-12-22")
        assert "Вы перенесли начало на 2026-12-22" in chat.messages[-1].text
        await chat.send("2026-12-15")
        assert "Повторы начинаются 2026-12-22" in chat.messages[-1].text
        await chat.send("2026-12-29")
        assert "Повторять до 2026-12-29 включительно" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.saved_entries[0][1]["until"] == "2026-12-29"

    asyncio.run(scenario())


def test_calendar_has_no_navigation_past_date_min_or_max():
    from bot.telegram.calendar import month_picker

    for edge, valid_month, invalid_label in (
        (date.min, "0001-02-01", "‹ Месяц"),
        (date.max, "9999-11-01", "Месяц ›"),
    ):
        _, markup = month_picker(edge, "token")
        buttons = {
            button.text: button.callback_data
            for row in markup.inline_keyboard
            for button in row
        }
        assert buttons[str(edge.day)] == f"f:token:day:{edge.isoformat()}"
        assert f"f:token:month:{valid_month}" in buttons.values()
        assert invalid_label not in buttons


def test_event_can_skip_repeat_and_optional_fields():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Мероприятия")
        await chat.press("Добавить мероприятие")
        for value in ("Клуб", "2026-12-01", "15:30"):
            await chat.send(value)
        for _ in range(3):
            await chat.press("Пропустить")
        await chat.press("Подтвердить")
        [(_, entry)] = app.saved_entries
        assert entry["period"] == "once"
        assert entry["until"] is None
        assert entry["place"] is None

    asyncio.run(scenario())


def test_group_messages_and_callbacks_are_ignored():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.update(text="/start", chat_type="group")
        await chat.update(callback="done:5", chat_type="group")
        assert not chat.bot.requests
        assert not app.completed

    asyncio.run(scenario())


def test_invalid_date_and_time_keep_the_task_draft():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Дела")
        await chat.press("Добавить дело")
        await chat.send("План")
        await chat.send("2026-02-29")
        assert "ГГГГ-ММ-ДД" in chat.messages[-1].text
        assert chat.button("Открыть календарь")
        await chat.send("2026-02-28")
        await chat.send("24:00")
        assert "ЧЧ:ММ" in chat.messages[-1].text
        assert chat.button("Выбрать время")
        await chat.send("23:59")
        assert "2026-02-28 23:59" in chat.messages[-1].text
        await chat.press("Исправить")
        await chat.press("Дата")
        await chat.press("Пропустить")
        await chat.press("Подтвердить")
        assert chat.app.saved_tasks == [(12, "План", None, None, None)]

    asyncio.run(scenario())


def test_task_pickers_after_errors_and_stale_buttons():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Дела")
        await chat.press("Добавить дело")
        await chat.send("План")
        await chat.send("21.11.2026")
        await chat.press("Открыть календарь")
        await chat.press("21")
        await chat.send("10:60")
        await chat.press("Выбрать время")

        def numbers():
            return [
                button.text
                for row in chat.messages[-1].reply_markup.inline_keyboard
                for button in row
                if button.text.isdigit()
            ]

        assert numbers() == [f"{i:02}" for i in range(24)]
        await chat.press("00")
        assert numbers() == [f"{i:02}" for i in range(60)]
        old_minute = chat.button("15")
        await chat.press("К часам")
        await chat.press("23")
        await chat.update(callback=old_minute)
        assert "не действует" in chat.bot.requests[-1].text
        await chat.press("59")
        assert "2026-11-21 23:59" in chat.messages[-1].text
        await chat.press("Исправить")
        await chat.press("Время")
        await chat.press("Выбрать время")
        await chat.press("00")
        await chat.press("00")
        await chat.press("Подтвердить")
        assert chat.app.saved_tasks == [
            (12, "План", "2026-11-21", "00:00", None)
        ]

    asyncio.run(scenario())


def test_class_pickers_validate_end_and_allow_manual_override():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Расписание пар")
        await chat.press("Добавить пару")
        await chat.send("Физика")
        assert "Выберите дату пары" in chat.messages[-1].text
        await chat.send("2026-11-25")
        for _ in range(2):
            await chat.press("Выбрать время")
            await chat.press("09")
            await chat.press("05")
        assert "Начало и конец пары совпадают" in chat.messages[-1].text
        await chat.press("Выбрать время")
        await chat.press("10")
        await chat.send("11:30")
        await chat.press("Один раз")
        for _ in range(3):
            await chat.press("Пропустить")
        await chat.press("Подтвердить")
        entry = chat.app.saved_entries[0][1]
        assert (entry["start"], entry["end"]) == ("09:05", "11:30")

    asyncio.run(scenario())


def test_reopen_calendar_after_bad_date_and_move_by_buttons():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Запланировать")
        await chat.press("Месяц ›")
        previous_day = chat.button("31")
        await chat.send("31/12")
        await chat.update(callback=previous_day)
        assert "не действует" in chat.bot.requests[-1].text
        await chat.press("Открыть календарь")
        assert "Декабрь 2026" in chat.messages[-1].text
        await chat.press("‹ Месяц")
        await chat.press("28")
        await chat.press("Алгебра · Семинар")
        await chat.press("Перенести")
        await chat.press("Только эту пару")
        await chat.send("2026-12-01")
        await chat.send("25:10")
        await chat.press("Выбрать время")
        await chat.press("16")
        await chat.press("07")
        await chat.press("Подтвердить")
        assert chat.app.moved == [
            (12, 7, "2026-11-27", "2026-12-01", "16:07", "one")
        ]

    asyncio.run(scenario())


def test_time_picker_manual_entry_and_cancel_for_event():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Мероприятия")
        await chat.press("Добавить мероприятие")
        await chat.send("Консультация")
        assert chat.messages[-1].text == (
            "Выберите дату мероприятия или введите ее в формате ГГГГ-ММ-ДД."
        )
        await chat.press("Открыть календарь")
        await chat.press("Закрыть")
        assert "Выберите дату мероприятия" in chat.messages[-1].text
        await chat.send("2027-01-21")
        await chat.press("Выбрать время")
        await chat.press("Ввести вручную")
        assert "ЧЧ:ММ, например 09:30" in chat.messages[-1].text
        await chat.send("12.43")
        await chat.press("Выбрать время")
        await chat.press("12")
        await chat.press("43")
        for _ in range(3):
            await chat.press("Пропустить")
        await chat.press("Подтвердить")
        assert chat.app.saved_entries[0][1]["start"] == "12:43"
        await chat.send("Мероприятия")
        await chat.press("Добавить мероприятие")
        await chat.send("Черновик")
        await chat.send("2027-01-22")
        await chat.press("Выбрать время")
        await chat.press("13")
        old_minute = chat.button("07")
        await chat.press("Главное меню")
        assert chat.messages[-1].reply_markup.keyboard
        await chat.update(callback=old_minute)
        assert "не действует" in chat.bot.requests[-1].text
        assert len(chat.app.saved_entries) == 1

    asyncio.run(scenario())


def test_time_picker_can_skip_after_invalid_manual_override():
    async def scenario():
        chat = Chat(Application())
        await chat.send("Дела")
        await chat.press("Добавить дело")
        await chat.send("Отчет")
        await chat.send("2027-01-21")
        await chat.press("Выбрать время")
        await chat.press("13")
        await chat.send("13:90")
        await chat.press("Выбрать время")
        await chat.press("07")
        await chat.press("Пропустить")
        await chat.press("Подтвердить")
        assert chat.app.saved_tasks == [
            (12, "Отчет", "2027-01-21", None, None)
        ]

    asyncio.run(scenario())
