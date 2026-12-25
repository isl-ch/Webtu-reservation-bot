from __future__ import annotations

from typing import Any, Awaitable, Callable
import asyncio
import time

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from aiogram.exceptions import TelegramAPIError

from bot.access import password_version, verify_password


class AuthorizedPrivateMiddleware(BaseMiddleware):
    def __init__(self, user_id: int, accounts=None) -> None:
        self.user_id = user_id
        self.accounts = accounts
        self.pending = {}
        self.attempts = {}
        self.global_attempts = []
        self.password_lock = asyncio.Lock()

    async def __call__(
        self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject, data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        chat = data.get("event_chat")
        if not user or not chat or chat.type != "private":
            if isinstance(event, CallbackQuery):
                await event.answer("Unauthorized", show_alert=True)
            elif isinstance(event, Message):
                await event.answer("This bot is private.")
            return None
        allowed = user.id == self.user_id
        encoded = self.accounts.settings.access_password_hash if self.accounts else None
        if not allowed and encoded:
            allowed = user.id in await self.accounts.registry.authorized_users(password_version(encoded))
        if not allowed:
            if isinstance(event, CallbackQuery):
                await event.answer("Use /unlock in private chat first.", show_alert=True)
                return None
            text = event.text or ""
            command = text.split(maxsplit=1)[0].split("@")[0] if text else ""
            if command == "/help":
                return await handler(event, data)
            elif command == "/cancel":
                self.pending.pop(user.id, None)
                await event.answer("Access-password prompt cancelled.")
            elif command == "/unlock" and encoded:
                self.pending[user.id] = time.monotonic() + 300
                await event.answer("Send the bot access password as a separate message. It passes through Telegram. "
                                   "I will try to delete it. This prompt expires in 5 minutes. /cancel to stop.")
            elif self.pending.get(user.id, 0) > time.monotonic() and text and command != "/start":
                try:
                    await event.delete()
                except TelegramAPIError:
                    await event.answer("Could not delete your password message; please delete it manually.")
                async with self.password_lock:
                    now = time.monotonic()
                    recent = [stamp for stamp in self.attempts.get(user.id, []) if now - stamp < 900]
                    self.global_attempts = [stamp for stamp in self.global_attempts if now - stamp < 60]
                    if len(recent) >= 5 or len(self.global_attempts) >= 30:
                        await event.answer("Too many attempts. Wait 15 minutes before trying again.")
                        return None
                    recent.append(now)
                    self.attempts[user.id] = recent
                    self.global_attempts.append(now)
                    valid = len(text) <= 1024 and await asyncio.to_thread(verify_password, text, encoded)
                    if valid:
                        await self.accounts.registry.authorize_user(user.id, password_version(encoded))
                        self.pending.pop(user.id, None)
                        self.attempts.pop(user.id, None)
                        await event.answer("✅ Access granted. Use /login to enter your own WebEtu credentials. "
                                           "Use /help for all commands.")
                    else:
                        await event.answer("Incorrect bot password. Try again or /cancel.")
            else:
                await event.answer("This bot requires an access password. Use /unlock, then /login for your WebEtu account.\n"
                                   "/start — Introduction. /help — Command guide.\n"
                                   "/cancel — Cancel the password prompt. Private chat only."
                                   if encoded else "This bot is private.")
            return None
        if self.accounts:
            client, db = await self.accounts.context(user.id)
            data.update(client=client, db=db, settings=client.settings)
        return await handler(event, data)

