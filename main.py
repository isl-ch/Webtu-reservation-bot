from __future__ import annotations

import asyncio
import argparse
import logging
from dataclasses import replace

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation

from bot.handlers import router
from bot.lifecycle import InFlightHandlers
from bot.instance import single_instance
from bot.accounts import Accounts
from bot.security import AuthorizedPrivateMiddleware
from config import Settings
from database.database import Database
from scheduler.scheduler import ReminderScheduler
from webetu.client import WebEtuClient


async def main(run_minutes: int | None = None) -> None:
    settings = Settings.load()
    with single_instance(settings.database_path):
        await run_bot(settings, run_minutes)


async def run_bot(settings: Settings, run_minutes: int | None = None) -> None:
    if run_minutes is not None:
        settings = replace(settings, run_minutes=run_minutes)
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx INFO logs include URL query parameters, including ONOU's token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    db = Database(settings.database_path)
    await db.initialize()
    client = WebEtuClient(settings)
    accounts = Accounts(settings, db, client)
    bot = Bot(settings.telegram_token)
    dispatcher = Dispatcher(storage=MemoryStorage(), events_isolation=SimpleEventIsolation())
    in_flight = InFlightHandlers()
    dispatcher.message.outer_middleware(in_flight)
    dispatcher.callback_query.outer_middleware(in_flight)
    guard = AuthorizedPrivateMiddleware(settings.authorized_user_id, accounts)
    dispatcher.message.middleware(guard)
    dispatcher.callback_query.middleware(guard)
    dispatcher.include_router(router)
    scheduler = ReminderScheduler(bot, db, settings, accounts=accounts)
    scheduler.start()
    lifetime = settings.run_minutes
    stop_task = None

    async def stop_after_window() -> None:
        await asyncio.sleep(lifetime * 60)
        logging.getLogger(__name__).info("Startup window complete; stopping bot polling")
        await dispatcher.stop_polling()

    try:
        await scheduler.check_due()
        if lifetime:
            stop_task = asyncio.create_task(stop_after_window())
        await dispatcher.start_polling(bot, settings=settings, db=db, client=client,
                                       close_bot_session=False)
    finally:
        if stop_task:
            stop_task.cancel()
            await asyncio.gather(stop_task, return_exceptions=True)
        scheduler.stop()
        await in_flight.drain()
        await accounts.close()
        await bot.session.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WebEtu Telegram meal reservation bot")
    parser.add_argument("--run-for-minutes", type=int, default=None,
                        help="Stop polling after this many minutes; 0 runs continuously")
    options = parser.parse_args()
    if options.run_for_minutes is not None and options.run_for_minutes < 0:
        parser.error("--run-for-minutes cannot be negative")
    asyncio.run(main(options.run_for_minutes))

