import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import SendMessage

from database.database import Database
from scheduler.scheduler import ReminderScheduler
from tests.test_client import settings


async def with_worker_wakeups(scenario):
    # Keep a timer alive while SQLite worker threads run. Restricted test
    # sandboxes may not deliver the selector's cross-thread socket wakeup.
    async def tick():
        while True:
            await asyncio.sleep(0.02)
    worker = asyncio.create_task(tick())
    try:
        await asyncio.wait_for(scenario, timeout=20)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def cycle(db, dates, *, meals=("breakfast", "lunch", "dinner"), dry_run=False):
    identifier = await db.create_cycle(dates, dry_run)
    for meal in meals:
        await db.record_attempt(identifier, meal, "1", "Restaurant", "success", "Verified")
    await db.finish_cycle(identifier, "success")
    return identifier


def test_reminder_follows_last_reserved_day_and_algiers_midnight(tmp_path, monkeypatch):
    async def run():
        current = datetime(2026, 12, 5, 22, 30, tzinfo=timezone.utc)

        class Clock:
            @staticmethod
            def now(tz):
                return current.astimezone(tz)

        monkeypatch.setattr("scheduler.scheduler.datetime", Clock)
        db = Database(tmp_path / "state.sqlite3")
        await db.initialize()
        await cycle(db, ["2026-12-04", "2026-12-05", "2026-12-06"])
        bot = AsyncMock()
        config = replace(settings(), database_path=db.path)
        scheduler = ReminderScheduler(bot, db, config)
        await scheduler.check_due()
        bot.send_message.assert_not_awaited()  # Still Dec 5 in Algeria.
        current = datetime(2026, 12, 5, 23, 30, tzinfo=timezone.utc)
        await scheduler.check_due()
        assert bot.send_message.await_count == 1  # Dec 6, 00:30 in Algeria.
        assert "2026-12-06 00:30" in bot.send_message.call_args.args[1]
        restarted = ReminderScheduler(bot, db, config)
        await restarted.check_due()
        assert bot.send_message.await_count == 1
        partial = await cycle(db, ["2026-12-07", "2026-12-08", "2026-12-09"], meals=("breakfast",))
        await cycle(db, ["2026-12-07", "2026-12-08", "2026-12-09"], dry_run=True)
        assert await db.reminder_coverage() == "2026-12-06"
        current = datetime(2026, 12, 6, 23, 30, tzinfo=timezone.utc)
        await restarted.check_due()  # Overdue and unanswered: next local day.
        assert bot.send_message.await_count == 2
        for meal in ("lunch", "dinner"):
            await db.record_attempt(partial, meal, "1", "Restaurant", "success", "Verified on retry")
        await db.finish_cycle(partial, "success")
        assert await db.reminder_coverage() == "2026-12-09"
        await restarted.check_due()
        assert bot.send_message.await_count == 2

    asyncio.run(with_worker_wakeups(run()))


def test_initial_reminder_send_failure_and_concurrent_restart(tmp_path):
    async def run():
        db = Database(tmp_path / "state.sqlite3")
        await db.initialize()
        bot = AsyncMock()
        bot.send_message.side_effect = TelegramNetworkError(
            method=SendMessage(chat_id=1, text="test"), message="offline")
        config = replace(settings(), database_path=db.path)
        one = ReminderScheduler(bot, db, config)
        two = ReminderScheduler(bot, db, config)
        await one.check_due()
        bot.send_message.side_effect = None
        bot.send_message.reset_mock()
        await asyncio.gather(one.check_due(), two.check_due())
        assert bot.send_message.await_count == 1
        assert await db.reminder_coverage() is None

    asyncio.run(with_worker_wakeups(run()))
