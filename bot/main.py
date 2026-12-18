"""Run the personal planner via python -m bot.main."""

import argparse
import asyncio
import logging
import os
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.exceptions import (
    TelegramNetworkError,
    TelegramNotFound,
    TelegramUnauthorizedError,
)
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.utils.token import TokenValidationError

from bot.bootstrap import build_app
from bot.db import reminders
from bot.reminders import run_worker
from bot.telegram import build_router
from bot.telegram.delivery import TelegramSender

RECONNECT_DELAY = 15
logger = logging.getLogger(__name__)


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


async def connect(bot, *, check_only):
    while True:
        try:
            user = await asyncio.wait_for(bot.me(), timeout=12)
        except (TelegramUnauthorizedError, TelegramNotFound):
            raise SystemExit("Telegram отклонил BOT_TOKEN.") from None
        except (TelegramNetworkError, asyncio.TimeoutError):
            message = (
                "Нет соединения с api.telegram.org. "
                "Проверьте сеть и доступ к Telegram."
            )
            if check_only:
                raise SystemExit(message) from None
            logger.warning("%s Повтор через %s с.", message, RECONNECT_DELAY)
            await asyncio.sleep(RECONNECT_DELAY)
        else:
            logger.info("Telegram доступен. Бот @%s", user.username)
            return


async def serve(*, check_only=False) -> None:
    try:
        bot = Bot(bot_token())
    except TokenValidationError:
        raise SystemExit("Проверьте формат BOT_TOKEN в .env.") from None
    async with bot:
        await connect(bot, check_only=check_only)
        if not check_only:
            await run_planner(bot)


async def run_planner(bot) -> None:
    app = build_app(os.environ.get("BOT_DB", "data/bot.sqlite3"))
    dp = Dispatcher(events_isolation=SimpleEventIsolation())
    dp.include_router(build_router(app))

    async def refill():
        while True:
            app.schedule.refill()
            await asyncio.sleep(3600)

    jobs = [
        asyncio.create_task(dp.start_polling(bot, close_bot_session=False)),
        asyncio.create_task(
            run_worker(
                app.db.connect,
                TelegramSender(bot),
                queue=reminders,
                clock=app.clock,
            )
        ),
        asyncio.create_task(refill()),
    ]
    try:
        finished, _ = await asyncio.wait(
            jobs, return_when=asyncio.FIRST_COMPLETED
        )
        for job in finished:
            job.result()
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Зачетный план")
    parser.add_argument(
        "--check", action="store_true", help="Проверить подключение и выйти"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(serve(check_only=args.check))
    except KeyboardInterrupt:
        logger.info("Бот остановлен.")


if __name__ == "__main__":
    main()
