"""Track in-flight handlers so timed shutdown can finish reservation results."""

import asyncio
import logging

from aiogram import BaseMiddleware


class InFlightHandlers(BaseMiddleware):
    def __init__(self) -> None:
        self.tasks: set[asyncio.Task] = set()

    async def __call__(self, handler, event, data):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            return await handler(event, data)
        finally:
            self.tasks.discard(task)

    async def drain(self, timeout: float = 120) -> None:
        active = set(self.tasks)
        if active:
            _, pending = await asyncio.wait(active, timeout=timeout)
            if pending:
                logging.getLogger(__name__).warning("Shutdown timed out waiting for active handlers")
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
