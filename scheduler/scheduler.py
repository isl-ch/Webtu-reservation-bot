from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from config import Settings
from database.database import Database


class ReminderScheduler:
    def __init__(self, bot: Bot, db: Database, settings: Settings, accounts=None) -> None:
        self.bot, self.db, self.settings = bot, db, settings
        self.tz = ZoneInfo(settings.timezone)
        self.scheduler = AsyncIOScheduler(timezone=self.tz)
        self._check_lock = asyncio.Lock()
        self.accounts = accounts

    async def check_due(self) -> None:
        async with self._check_lock:
            if self.accounts:
                for user_id in await self.accounts.user_ids():
                    client, db = await self.accounts.context(user_id)
                    check = ReminderScheduler(self.bot, db, client.settings)
                    await check.check_due()
                return
            now = datetime.now(self.tz)
            coverage = await self.db.reminder_coverage()
            if coverage and now.date() < date.fromisoformat(coverage):
                return
            period = coverage or "no-reservations"
            today = now.date().isoformat()
            if not await self.db.claim_reminder(period, today):
                return
            message = "🍽️ It's time to configure your WebEtu meal reservations for the next three days!"
            if coverage:
                message += f"\n📅 Your last reserved day: {coverage}."
            message += f"\n🕒 Local time: {now:%Y-%m-%d %H:%M} ({self.settings.timezone})."
            if self.settings.run_minutes:
                message += f"\nThe bot runs for {self.settings.run_minutes} minutes after PC startup; respond while it is online."
            message += "\n\nUse /reserve to begin."
            try:
                await self.bot.send_message(self.settings.authorized_user_id, message)
            except TelegramAPIError:
                await self.db.release_reminder(period, today)
                logging.getLogger(__name__).warning("Reminder delivery failed; will check again")
                return
            await self.db.complete_reminder(period, today, now.isoformat())

    def start(self) -> None:
        self.scheduler.add_job(self.check_due, IntervalTrigger(minutes=1), id="reminder-catchup", max_instances=1, coalesce=True)
        self.scheduler.start()

    def stop(self) -> None:
        self.scheduler.shutdown(wait=False)

