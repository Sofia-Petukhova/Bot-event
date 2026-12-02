"""Run the personal planner via python -m bot.main."""

import asyncio
import logging
import os
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatType
from aiogram.fsm.storage.memory import SimpleEventIsolation

from bot.bootstrap import build_app
from bot.db import reminders
from bot.reminders import run_worker
from bot.telegram import build_router
from bot.telegram.delivery import TelegramSender


def bot_token() -> str:
    value = os.environ.get("BOT_TOKEN")
    if not value:
        path = Path(".env")
        if path.is_file():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                key, _, raw = line.partition("=")
                if key.strip() == "BOT_TOKEN":
                    value = raw.strip().strip("\"'")
                    break
    if not value:
        raise SystemExit("Укажите BOT_TOKEN в окружении или локальном .env")
    return value


async def serve():
    bot = Bot(bot_token())
    app = build_app(os.environ.get("BOT_DB", "data/bot.sqlite3"))
    dp = Dispatcher(events_isolation=SimpleEventIsolation())
    router = build_router(app)
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)
    dp.include_router(router)

    async def refill():
        while True:
            app.schedule.refill()
            await asyncio.sleep(3600)

    jobs = [
        asyncio.create_task(dp.start_polling(bot, close_bot_session=False)),
        asyncio.create_task(
            run_worker(app.db.connect, TelegramSender(bot), queue=reminders)
        ),
        asyncio.create_task(refill()),
    ]
    try:
        finished, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        for job in finished:
            job.result()
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await bot.session.close()


def main():
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve())


if __name__ == "__main__":
    main()
