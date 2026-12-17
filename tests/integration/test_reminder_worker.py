import asyncio
import sqlite3
from contextlib import closing, suppress
from datetime import datetime, timedelta, timezone

import pytest

from bot.db import reminders
from bot.reminders import run_worker


def test_connector_failure_retries_after_restart_without_duplicates(connect):
    from aiogram.exceptions import TelegramNetworkError
    from aiogram.methods import SendMessage
    from aiohttp import ClientConnectorError

    from bot.telegram.delivery import TelegramSender

    now = datetime(2026, 12, 17, 7, tzinfo=timezone.utc)
    delivered = []
    attempted = asyncio.Event()

    class Transport:
        async def send_message(self, owner, text, reply_markup):
            attempted.set()
            if not online:
                error = TelegramNetworkError(
                    method=SendMessage(chat_id=owner, text=text),
                    message="Connection failed",
                )
                error.original = ClientConnectorError(
                    None, ConnectionRefusedError()
                )
                raise error
            delivered.append((owner, text))

    async def attempt():
        attempted.clear()
        worker = asyncio.create_task(
            run_worker(
                connect,
                TelegramSender(Transport()),
                queue=reminders,
                clock=lambda: now,
            )
        )
        try:
            await asyncio.wait_for(attempted.wait(), timeout=1)
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

    with closing(connect()) as conn, conn:
        reminders.ensure(conn, 1, "task", "7", [(now, "Тест")])

    async def scenario():
        nonlocal online, now
        await attempt()
        with closing(connect()) as conn:
            row = conn.execute("SELECT * FROM reminders").fetchone()
            assert row["status"] == "pending"
            assert row["next_attempt_at"] > now.timestamp()
        online = True
        now += timedelta(minutes=5)
        await attempt()
        with closing(connect()) as conn, conn:
            assert reminders.claim_due(conn, now) is None
        assert delivered == [(1, "Тест")]

    online = False
    asyncio.run(scenario())


def test_timeout_after_request_is_not_retried():
    from aiogram.exceptions import TelegramNetworkError
    from aiogram.methods import SendMessage

    from bot.telegram.delivery import TelegramSender

    class Transport:
        async def send_message(self, owner, text, reply_markup):
            error = TelegramNetworkError(
                method=SendMessage(chat_id=owner, text=text),
                message="Read timeout",
            )
            error.original = asyncio.TimeoutError()
            raise error

    with pytest.raises(TelegramNetworkError) as caught:
        asyncio.run(TelegramSender(Transport())(1, "Тест"))
    assert getattr(caught.value, "retry_after", None) is None


class RateLimit(Exception):
    retry_after = 30


@pytest.fixture
def connect(tmp_path):
    def connect():
        conn = sqlite3.connect(tmp_path / "reminders.sqlite")
        conn.row_factory = sqlite3.Row
        return conn

    with closing(connect()) as conn, conn:
        reminders.init(conn)
    return connect


def test_worker_only_sends_current_notifications_and_passes_task_id(connect):
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    future = past + timedelta(hours=1)
    notices = [(past, "Дело"), (future, "Следующее напоминание")]
    with closing(connect()) as conn, conn:
        reminders.replace(conn, 123, "task", "7", notices)
        reminders.replace(
            conn, 123, "event", "8:2026-11-27", [(past, "Встреча")]
        )
        reminders.replace(conn, 999, "task", "9", [(past, "Отменённое дело")])
        reminders.replace(conn, 999, "task", "9", [])

    deliveries = []

    async def send(owner, text, task_id=None):
        deliveries.append((owner, text, task_id))

    async def check():
        worker = asyncio.create_task(
            run_worker(connect, send, queue=reminders)
        )
        try:
            for _ in range(50):
                if len(deliveries) == 2:
                    break
                await asyncio.sleep(0.01)
            with closing(connect()) as conn, conn:
                reminders.replace(conn, 123, "task", "7", notices)
                result = conn.execute(
                    "SELECT text, status FROM reminders"
                ).fetchall()
            assert {tuple(row) for row in result} == {
                ("Дело", "sent"),
                ("Встреча", "sent"),
                ("Следующее напоминание", "pending"),
            }
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

    asyncio.run(check())
    assert deliveries == [(123, "Дело", 7), (123, "Встреча", None)]


def test_cancelling_an_in_flight_reminder_prevents_a_retry(connect):
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    with closing(connect()) as conn, conn:
        reminders.replace(conn, 123, "task", "7", [(past, "Дело")])

    async def check():
        attempted = asyncio.Event()

        async def send(owner, text, task_id=None):
            with closing(connect()) as conn, conn:
                reminders.replace(conn, owner, "task", str(task_id), [])
            attempted.set()
            raise RateLimit

        worker = asyncio.create_task(
            run_worker(connect, send, queue=reminders)
        )
        try:
            await asyncio.wait_for(attempted.wait(), timeout=1)
            with closing(connect()) as conn:
                pending = conn.execute(
                    "SELECT COUNT(*) FROM reminders WHERE status = 'pending'"
                ).fetchone()[0]
            assert pending == 0
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

    asyncio.run(check())


@pytest.mark.parametrize(
    ("error", "status"), [(RateLimit(), "pending"), (OSError(), "unknown")]
)
def test_worker_records_delivery_failure_and_only_retries_known_rejection(
    connect, error, status
):
    start = datetime.now(timezone.utc)
    past = start - timedelta(minutes=1)
    with closing(connect()) as conn, conn:
        reminders.replace(conn, 123, "task", "7", [(past, "Дело")])

    async def check():
        attempted = asyncio.Event()

        async def send(owner, text, task_id=None):
            attempted.set()
            raise error

        worker = asyncio.create_task(
            run_worker(connect, send, queue=reminders)
        )
        try:
            await asyncio.wait_for(attempted.wait(), timeout=1)
            with closing(connect()) as conn, conn:
                reminders.ensure(conn, 123, "task", "7", [(past, "Дело")])
                reminders.replace(conn, 123, "task", "7", [(past, "Дело")])
                row = conn.execute(
                    "SELECT status, next_attempt_at FROM reminders"
                ).fetchone()
                assert row["status"] == status
                if status == "pending":
                    assert row["next_attempt_at"] >= start.timestamp() + 30
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

    asyncio.run(check())


def test_worker_restart_recovers_interrupted_delivery_and_keeps_retry_time(
    connect,
):
    now = datetime.now(timezone.utc)
    past = now - timedelta(minutes=1)
    retry_at = now + timedelta(minutes=30)
    notices = {
        "1": "Доставлено",
        "2": "Отменено",
        "3": "Отложено",
        "4": "Прервано",
        "5": "К отправке",
    }

    with closing(connect()) as conn, conn:
        for key, label in notices.items():
            reminders.ensure(conn, 123, "task", key, [(past, label)])

    # Commit each claim. Simulate a crash before the fourth result.
    with closing(connect()) as conn, conn:
        sent = reminders.claim_due(conn, now)
        reminders.finish(conn, sent["id"], "sent")
    with closing(connect()) as conn, conn:
        cancelled = reminders.claim_due(conn, now)
        reminders.replace(conn, 123, "task", cancelled["key"], [])
    with closing(connect()) as conn, conn:
        delayed = reminders.claim_due(conn, now)
        reminders.retry(conn, delayed["id"], retry_at)
    with closing(connect()) as conn, conn:
        interrupted = reminders.claim_due(conn, now)
        assert interrupted["text"] == "Прервано"

    deliveries = []

    async def check():
        delivered = asyncio.Event()

        async def send(owner, text, task_id=None):
            deliveries.append((owner, text, task_id))
            delivered.set()

        worker = asyncio.create_task(
            run_worker(connect, send, queue=reminders)
        )
        try:
            await asyncio.wait_for(delivered.wait(), timeout=1)
            with closing(connect()) as conn, conn:
                rows = conn.execute(
                    "SELECT text, status, next_attempt_at FROM reminders"
                ).fetchall()
            assert {row["text"]: row["status"] for row in rows} == {
                "Доставлено": "sent",
                "Отменено": "cancelled",
                "Отложено": "pending",
                "Прервано": "unknown",
                "К отправке": "sent",
            }
            deferred = next(row for row in rows if row["text"] == "Отложено")
            assert deferred["next_attempt_at"] == retry_at.timestamp()
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

    asyncio.run(check())
    assert deliveries == [(123, "К отправке", 5)]

    with closing(connect()) as conn, conn:
        assert (
            reminders.claim_due(conn, retry_at - timedelta(seconds=1)) is None
        )
    with closing(connect()) as conn, conn:
        assert reminders.claim_due(conn, retry_at)["text"] == "Отложено"


def test_worker_uses_application_clock_for_claim_and_retry(connect):
    now = datetime(2099, 1, 1, tzinfo=timezone.utc)
    with closing(connect()) as conn, conn:
        reminders.ensure(conn, 1, "task", "7", [(now, "Доклад")])

    async def scenario():
        attempted = asyncio.Event()

        async def send(owner, text, task_id=None):
            attempted.set()
            raise RateLimit

        worker = asyncio.create_task(
            run_worker(connect, send, queue=reminders, clock=lambda: now)
        )
        try:
            await asyncio.wait_for(attempted.wait(), timeout=1)
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

    asyncio.run(scenario())
    with closing(connect()) as conn:
        row = conn.execute("SELECT * FROM reminders").fetchone()
        assert row["next_attempt_at"] == now.timestamp() + 30
        assert row["status"] == "pending"
