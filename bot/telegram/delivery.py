"""Telegram adapter for the reminder worker."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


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
        await self.bot.send_message(owner, text, reply_markup=keyboard)
