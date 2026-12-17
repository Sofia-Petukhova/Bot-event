import asyncio

import pytest
from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.methods import GetMe
from aiogram.types import User

from bot.main import bot_token, serve


def test_reads_utf8_env_with_bom(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    (tmp_path / ".env").write_text(
        'BOT_TOKEN="local-test"\n# Инструкция', encoding="utf-8-sig"
    )
    assert bot_token() == "local-test"
    monkeypatch.setenv("BOT_TOKEN", "environment-test")
    assert bot_token() == "environment-test"


def test_startup_creates_database_and_closes_session(tmp_path, monkeypatch):
    path = tmp_path / "data" / "test.sqlite3"
    monkeypatch.setenv("BOT_TOKEN", "123:TEST")
    monkeypatch.setenv("BOT_DB", str(path))
    sessions = []

    async def offline_me(self):
        return User(id=123, is_bot=True, first_name="Test")

    async def offline_polling(self, bot, **kwargs):
        sessions.append(await bot.session.create_session())
        await asyncio.sleep(0)

    monkeypatch.setattr(Bot, "get_me", offline_me)
    monkeypatch.setattr(Dispatcher, "start_polling", offline_polling)
    asyncio.run(serve())
    assert path.is_file()
    assert sessions[0].closed


def test_startup_waits_for_connection_before_polling(tmp_path, monkeypatch):
    from bot import main

    monkeypatch.setenv("BOT_TOKEN", "123:TEST")
    monkeypatch.setenv("BOT_DB", str(tmp_path / "offline.db"))
    attempts = []

    async def intermittent(self):
        attempts.append(1)
        if len(attempts) == 1:
            raise TelegramNetworkError(method=GetMe(), message="offline")
        return User(id=123, is_bot=True, first_name="Test")

    async def polling(self, bot, **kwargs):
        assert len(attempts) == 2
        assert (await bot.me()).id == 123

    monkeypatch.setattr(Bot, "get_me", intermittent)
    monkeypatch.setattr(Dispatcher, "start_polling", polling)
    monkeypatch.setattr(main, "RECONNECT_DELAY", 0, raising=False)
    asyncio.run(asyncio.wait_for(serve(), timeout=2))
    assert len(attempts) == 2


def test_check_only_never_opens_database(tmp_path, monkeypatch):
    path = tmp_path / "check.db"
    monkeypatch.setenv("BOT_TOKEN", "123:TEST")
    monkeypatch.setenv("BOT_DB", str(path))

    async def offline(self):
        raise TelegramNetworkError(method=GetMe(), message="offline")

    async def online(self):
        return User(id=123, is_bot=True, first_name="Test")

    monkeypatch.setattr(Bot, "get_me", offline)
    with pytest.raises(SystemExit, match="api.telegram.org"):
        asyncio.run(asyncio.wait_for(serve(check_only=True), timeout=2))
    monkeypatch.setattr(Bot, "get_me", online)
    asyncio.run(asyncio.wait_for(serve(check_only=True), timeout=2))
    assert not path.exists()


def test_unauthorized_token_stays_private(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_DB", str(tmp_path / "unauthorized.db"))

    async def unauthorized(self):
        raise TelegramUnauthorizedError(method=GetMe(), message="123:TEST")

    monkeypatch.setenv("BOT_TOKEN", "123:TEST")
    monkeypatch.setattr(Bot, "get_me", unauthorized)
    with pytest.raises(SystemExit, match="BOT_TOKEN") as caught:
        asyncio.run(asyncio.wait_for(serve(), timeout=2))
    assert "123:TEST" not in str(caught.value)
