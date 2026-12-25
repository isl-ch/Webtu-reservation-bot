import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import Message

from bot.access import hash_password, password_version, verify_password
from bot.accounts import Accounts
from bot.security import AuthorizedPrivateMiddleware
from database.database import Database
from scheduler.scheduler import ReminderScheduler
from tests.test_client import settings
from tests.test_scheduler import with_worker_wakeups, cycle
from webetu.client import WebEtuClient


def test_access_password_hash_is_salted_and_verified():
    encoded = hash_password("test-access-password")
    assert "test-access-password" not in encoded
    assert encoded != hash_password("test-access-password")
    assert verify_password("test-access-password", encoded)
    assert not verify_password("incorrect", encoded)
    assert not verify_password("anything", "bad-format")


def test_unlock_enrollment_private_chat_rate_limit_and_password_rotation(tmp_path, monkeypatch):
    # This sandbox blocks the default executor's shutdown socket wakeup.
    # Exercise the real verifier inline while retaining the production offload.
    async def inline(function, *args):
        return function(*args)
    monkeypatch.setattr("bot.security.asyncio.to_thread", inline)
    async def run():
        db = Database(tmp_path / "owner.sqlite3")
        await db.initialize()
        config = replace(settings(), database_path=db.path, access_password_hash=hash_password("access-password"))
        client = WebEtuClient(config)
        accounts = Accounts(config, db, client)
        guard = AuthorizedPrivateMiddleware(config.authorized_user_id, accounts)
        handler = AsyncMock()
        user_id = config.authorized_user_id + 10
        data = {"event_from_user": SimpleNamespace(id=user_id), "event_chat": SimpleNamespace(type="private")}

        def message(text):
            event = MagicMock(spec=Message)
            event.text = text
            event.answer = AsyncMock()
            event.delete = AsyncMock()
            return event

        try:
            await guard(handler, message("/login"), data)
            handler.assert_not_awaited()
            await guard(handler, message("/unlock"), data)
            secret = message("access-password")
            await guard(handler, secret, data)
            secret.delete.assert_awaited_once()
            assert user_id in await accounts.user_ids()
            await guard(handler, message("/login"), data)
            assert data["client"] is not client
            assert data["client"].settings.webetu_password is None
            handler.assert_awaited_once()
            handler.reset_mock()
            data["event_chat"].type = "group"
            await guard(handler, message("/login"), data)
            handler.assert_not_awaited()
            data["event_chat"].type = "private"
            accounts.settings = replace(config, access_password_hash=hash_password("new-access-password"))
            assert user_id not in await accounts.user_ids()
            await guard(handler, message("/login"), data)
            handler.assert_not_awaited()
            await guard(handler, message("/unlock"), data)
            for _ in range(6):
                rejected = message("wrong-password")
                await guard(handler, rejected, data)
            assert "Too many" in rejected.answer.call_args.args[0]
        finally:
            await accounts.close()
    asyncio.run(with_worker_wakeups(run()))


def test_accounts_isolate_history_credentials_retries_and_reminders(tmp_path):
    async def run():
        db = Database(tmp_path / "owner.sqlite3")
        await db.initialize()
        config = replace(settings(), database_path=db.path, access_password_hash=hash_password("access-password"))
        accounts = Accounts(config, db, WebEtuClient(config))
        guest = config.authorized_user_id + 1
        await db.authorize_user(guest, password_version(config.access_password_hash))
        try:
            guest_client, guest_db = await accounts.context(guest)
            identifier = await cycle(db, ["2099-12-04", "2099-12-05", "2099-12-06"])
            assert await guest_db.recent_history() == []
            assert await guest_db.retry_context(identifier, "breakfast") is None
            assert guest_client.settings.credentials_path != config.credentials_path
            bot = AsyncMock()
            await ReminderScheduler(bot, db, config, accounts).check_due()
            bot.send_message.assert_awaited_once()
            assert bot.send_message.call_args.args[0] == guest
            assert guest in await Accounts(config, db, accounts.clients[config.authorized_user_id]).user_ids()
        finally:
            await accounts.close()
    asyncio.run(with_worker_wakeups(run()))
