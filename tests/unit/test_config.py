import asyncio

from aiogram import Dispatcher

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

    async def offline_polling(self, bot, **kwargs):
        sessions.append(await bot.session.create_session())
        await asyncio.sleep(0)

    monkeypatch.setattr(Dispatcher, "start_polling", offline_polling)
    asyncio.run(serve())
    assert path.is_file()
    assert sessions[0].closed
