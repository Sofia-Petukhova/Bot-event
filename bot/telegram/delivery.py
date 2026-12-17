"""Telegram adapter for the reminder worker."""

from aiogram.exceptions import TelegramNetworkError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiohttp import ClientConnectorError


class ConnectionUnavailable(Exception):
    """The request could not leave the client. A retry is safe."""

    retry_after = 30


class TelegramSender:
    def __init__(self, bot):
        self.bot = bot

    async def __call__(self, owner, text, task_id=None):
        keyboard = None
        if task_id is not None:
            button = InlineKeyboardButton(
                text="Готово", callback_data=f"done:{task_id}"
            )
            keyboard = InlineKeyboardMarkup(inline_keyboard=[[button]])
        try:
            await self.bot.send_message(owner, text, reply_markup=keyboard)
        except TelegramNetworkError as error:
            cause = getattr(error, "original", None) or error.__cause__
            if isinstance(cause or error.__context__, ClientConnectorError):
                raise ConnectionUnavailable from None
            raise
