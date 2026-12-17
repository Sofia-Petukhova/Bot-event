"""Deliver due reminders outside a database transaction."""

import asyncio
import logging
from contextlib import closing
from datetime import timedelta

from bot.clock import utc_now

logger = logging.getLogger(__name__)


async def run_worker(connect, send, *, queue, clock=utc_now) -> None:
    """Deliver reminders as the sole worker for this queue."""
    with closing(connect()) as conn, conn:
        interrupted = queue.recover_interrupted(conn)
    if interrupted:
        logger.warning(
            "Delivery result unknown for %s interrupted reminders", interrupted
        )

    while True:
        with closing(connect()) as conn, conn:
            notice = queue.claim_due(conn, clock())
        if notice is None:
            await asyncio.sleep(1)
            continue

        try:
            if notice["kind"] == "task":
                await send(
                    notice["owner"], notice["text"], task_id=int(notice["key"])
                )
            else:
                await send(notice["owner"], notice["text"])
        except asyncio.CancelledError:
            with closing(connect()) as conn, conn:
                queue.finish(conn, notice["id"], "unknown")
            raise
        except Exception as exc:
            # Only retry known rejections and pre-request failures.
            delay = getattr(exc, "retry_after", None)
            with closing(connect()) as conn, conn:
                if delay is None:
                    queue.finish(conn, notice["id"], "unknown")
                    logger.warning(
                        "Unknown delivery result for reminder %s",
                        notice["id"],
                    )
                else:
                    retry_at = clock() + timedelta(seconds=max(1, delay))
                    queue.retry(conn, notice["id"], retry_at)
                    logger.warning(
                        "Reminder %s deferred for %s seconds",
                        notice["id"],
                        delay,
                    )
        else:
            with closing(connect()) as conn, conn:
                queue.finish(conn, notice["id"], "sent")
