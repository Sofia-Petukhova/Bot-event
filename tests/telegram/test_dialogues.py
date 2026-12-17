import asyncio
from datetime import date, datetime, timezone

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import Update


class RecordingBot(Bot):
    def __init__(self):
        super().__init__("123:TEST")
        self.requests = []

    async def __call__(self, method, request_timeout=None):
        self.requests.append(method)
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
                "title": "Отчёт",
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
            if isinstance(request, SendMessage)
        ]

    def button(self, label):
        keyboard = self.messages[-1].reply_markup.inline_keyboard
        return next(
            button.callback_data
            for row in keyboard
            for button in row
            if button.text == label
        )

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
            "Выбрать дату",
            "Расписание",
            "Дела",
            "Мероприятия",
            "Часовой пояс",
        ):
            assert label in greeting.text
        assert "Красноярск" in question.text
        assert "03:30" in chat.messages[-1].text
        await chat.press("Выбрать другой часовой пояс")
        await chat.send("invalid")
        assert 66 not in app.zones
        await chat.send("Asia/Vladivostok")
        assert app.zones[66] == "Asia/Vladivostok"
        await chat.send("/start")
        assert "Владивосток" in chat.messages[-1].text
        await chat.press("Да")
        await chat.send("Сегодня")
        assert app.agenda_days == [(66, "2026-11-21", True)]

    asyncio.run(scenario())


def test_restart_blocks_menu_and_old_callbacks_until_zone_choice(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        app = build_app(tmp_path / "restart.db")
        app.set_zone(12, "Europe/Moscow")
        task = app.save_task(12, "Отчёт", "2030-01-02", "10:00")
        chat = Chat(app)
        await chat.send("Дела")
        old_add = chat.button("Добавить дело")
        await chat.send("/start")
        assert chat.messages[-2].reply_markup.remove_keyboard
        assert "Москва" in chat.messages[-1].text
        old_yes = chat.button("Да")
        for action in (old_add, f"done:{task}", "tasks:open"):
            await chat.update(callback=action)
            assert "часовой пояс" in chat.bot.requests[-1].text
        assert app.tasks(12)[0]["id"] == task
        for text in ("Дела", "Сегодня", "Выбрать дату", "Расписание"):
            await chat.send(text)
            assert "часовой пояс" in chat.messages[-1].text
        await chat.send("/timezone")
        await chat.update(callback=old_yes)
        assert "не действует" in chat.bot.requests[-1].text
        await chat.press("Красноярск")
        assert app.zone(12) == "Europe/Moscow"
        assert "10:00 → 14:00" in chat.messages[-1].text
        await chat.press("✈️ Перевести время записей")
        assert "Дела — 1" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.zone(12) == "Asia/Krasnoyarsk"
        assert app.tasks(12)[0]["due_time"] == "14:00"
        assert chat.messages[-1].reply_markup.keyboard
        await chat.send("Дела")
        assert "Отчёт" in chat.messages[-1].text

    asyncio.run(scenario())


def test_menu_labels_are_valid_titles_and_cancel_restores_navigation():
    async def scenario():
        app = Application()
        chat = Chat(app)
        for label in (
            "Сегодня",
            "Дела",
            "Расписание",
            "Мероприятия",
            "Выбрать дату",
            "Часовой пояс",
        ):
            await chat.send("Дела")
            await chat.press("Добавить дело")
            await chat.send(label)
            assert "дедлайна" in chat.messages[-1].text
            await chat.press("Пропустить")
            await chat.press("Подтвердить")
            assert app.saved_tasks[-1][1] == label
        await chat.send("Расписание")
        await chat.press("Добавить пару")
        await chat.send("Расписание")
        await chat.press("Отменить ввод")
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
        row = chat.messages[-1].reply_markup.keyboard[-1]
        assert [button.text for button in row] == [
            "Мероприятия",
            "Часовой пояс",
        ]
        await chat.send(row[1].text)
        await chat.press("Москва")
        assert app.zone(12) == "Europe/Moscow"
        await chat.send("Выбрать дату")
        await chat.send("Часовой пояс")
        await chat.press("Отменить ввод")
        assert app.zone(12) == "Europe/Moscow"
        await chat.send("/start")
        await chat.press("Да")
        assert chat.messages[-1].reply_markup.keyboard[-1] == row

    asyncio.run(scenario())


def test_timezone_change_requires_fresh_confirmation(tmp_path):
    from bot.bootstrap import build_app

    async def scenario():
        app = build_app(tmp_path / "profile.db")
        app.set_zone(12, "UTC")
        app.save_entry(
            12, "event", "Планёрка", "2030-01-02", "10:00", "weekly"
        )
        chat = Chat(app)
        await chat.send("/timezone")
        assert "город" in chat.messages[-1].text
        await chat.press("Москва")
        assert app.zone(12) == "UTC"
        await chat.press("✈️ Перевести время записей")
        old = chat.button("Подтвердить")
        await chat.press("Назад")
        await chat.press("Отмена")
        await chat.update(callback=old)
        assert app.zone(12) == "UTC"
        await chat.send("/timezone")
        await chat.send("Europe/Moscow")
        await chat.press("🕐 Оставить время без изменений")
        assert "Мероприятия — 1" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.zone(12) == "Europe/Moscow"
        assert app.entries(12, "2030-01-02")[0]["start"] == "10:00"
        await chat.send("Часовой пояс")
        await chat.press("Москва")
        assert chat.messages[-1].reply_markup.keyboard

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
        await chat.press("Отчёт")
        await chat.press("Изменить")
        await chat.press("Дата дедлайна")
        await chat.send("2026-11-23")
        await chat.press("Исправить")
        await chat.press("Время дедлайна")
        await chat.send("14:30")
        await chat.press("Подтвердить")
        assert app.saved_tasks == [(12, "Отчёт", "2026-11-23", "14:30", 5)]

    asyncio.run(scenario())


def test_class_creation_preserves_custom_lesson_type_and_optional_fields():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Расписание")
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


def test_calendar_opens_completed_tasks_and_recurring_occurrence_actions():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Выбрать дату")
        await chat.send("2026-11-21")
        assert "✅ Курсовая" in chat.messages[-1].text
        assert "Выполнено" in chat.messages[-1].text
        await chat.send("Выбрать дату")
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
        await chat.send("Выбрать дату")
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
        await chat.press("Еженедельно")
        await chat.send("2026-12-15")
        await chat.send("Библиотека")
        await chat.press("Пропустить")
        assert "Последний день повторов: 2026-12-15" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.entries(12, "2026-12-15")[0]["place"] == "Библиотека"

        await chat.send("Выбрать дату")
        await chat.send("2026-12-08")
        await chat.press("Клуб")
        await chat.press("Перенести")
        await chat.press("Эту и все следующие")
        await chat.send("2026-12-09")
        await chat.send("16:00")
        await chat.press("Подтвердить")
        assert app.entries(12, "2026-12-01")[0]["start"] == "15:30"
        assert app.entries(12, "2026-12-08") == []
        assert app.entries(12, "2026-12-09")[0]["start"] == "16:00"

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
        await chat.send("Расписание")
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
        await chat.press("Отменить ввод")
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
            assert "недоступно" in chat.bot.requests[-1].text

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
        await chat.send("Расписание")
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
        await chat.send("Выбрать дату")
        await chat.send("2026-11-28")
        await chat.press("Алгебра · Семинар")
        await chat.press("Изменить")
        await chat.press("Название")
        await chat.send("Линейная алгебра")
        assert "ко всем вхождениям" in chat.messages[-1].text
        assert "выбранная часть" in chat.messages[-1].text
        await chat.press("Подтвердить")
        assert app.edited == [(12, 7, {"title": "Линейная алгебра"})]

    asyncio.run(scenario())


def test_start_restores_main_menu_and_invalidates_title_entry():
    async def scenario():
        app = Application()
        chat = Chat(app)
        await chat.send("Дела")
        await chat.press("Добавить дело")
        assert chat.messages[-2].reply_markup.remove_keyboard
        previous_abort = chat.button("Отменить ввод")
        await chat.send("/start")
        await chat.press("Да")
        assert chat.messages[-1].reply_markup.keyboard
        await chat.send("Сегодня")
        assert app.agenda_days[0][2] is True
        await chat.update(callback=previous_abort)
        assert chat.bot.requests[-1].text == "Эта кнопка уже не действует."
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
        await chat.press("Еженедельно")
        await chat.send("2026-12-15")
        await chat.press("Пропустить")
        await chat.press("Пропустить")
        await chat.press("Исправить")
        await chat.press("Дата")
        await chat.send("2026-12-22")
        assert "новый последний день повторов" in chat.messages[-1].text
        await chat.send("2026-12-15")
        assert "не раньше первой даты" in chat.messages[-1].text
        await chat.send("2026-12-29")
        assert "Последний день повторов: 2026-12-29" in chat.messages[-1].text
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
        await chat.send("2026-02-28")
        await chat.send("24:00")
        assert "ЧЧ:ММ" in chat.messages[-1].text
        await chat.send("23:59")
        assert "2026-02-28 23:59" in chat.messages[-1].text
        await chat.press("Исправить")
        await chat.press("Дата дедлайна")
        await chat.press("Пропустить")
        await chat.press("Подтвердить")
        assert chat.app.saved_tasks == [(12, "План", None, None, None)]

    asyncio.run(scenario())
