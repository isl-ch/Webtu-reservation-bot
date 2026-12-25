import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from bot.handlers import login, login_username, login_password
from bot.states import LoginFlow
from tests.test_client import settings
from webetu.authentication import CredentialStore, CredentialStoreError
from webetu.client import WebEtuClient, WebEtuError


def test_credentials_are_encrypted_private_and_bound_to_telegram_owner(tmp_path):
    encrypted = tmp_path / "secrets/login.enc"
    key = tmp_path / "secrets/key"
    store = CredentialStore(encrypted, key, 1)
    store.save("registration-123", "a-unique-password")
    assert store.load() == ("registration-123", "a-unique-password")
    assert b"a-unique-password" not in encrypted.read_bytes()
    assert b"registration-123" not in encrypted.read_bytes()
    assert encrypted.stat().st_mode & 0o777 == 0o600
    assert key.stat().st_mode & 0o777 == 0o600
    original_key = key.read_bytes()
    store.ensure_key()
    assert key.read_bytes() == original_key
    with pytest.raises(CredentialStoreError, match="different Telegram user"):
        CredentialStore(encrypted, key, 2).load()


def test_chat_login_deletes_both_messages_and_never_puts_password_in_fsm():
    async def run():
        storage = MemoryStorage()
        state = FSMContext(storage, StorageKey(bot_id=1, chat_id=1, user_id=1))
        command = SimpleNamespace(answer=AsyncMock())
        await login(command, state)
        assert await state.get_state() == LoginFlow.username.state
        username = SimpleNamespace(text="registration-123", delete=AsyncMock(), answer=AsyncMock())
        await login_username(username, state)
        username.delete.assert_awaited_once()
        assert await state.get_state() == LoginFlow.password.state
        password = SimpleNamespace(text=" /secret password ", delete=AsyncMock(), answer=AsyncMock())
        client = SimpleNamespace(authenticate=AsyncMock(), restaurant_catalog=SimpleNamespace(
            restaurants=[1], for_meal=lambda meal: [1]))
        await login_password(password, state, client)
        password.delete.assert_awaited_once()
        client.authenticate.assert_awaited_once_with("registration-123", " /secret password ", remember=True)
        assert await state.get_data() == {}
        assert await state.get_state() is None
        assert "secret password" not in repr(password.answer.call_args_list)
        await storage.close()
    asyncio.run(run())


def test_expired_login_does_not_authenticate_or_store_password():
    async def run():
        storage = MemoryStorage()
        state = FSMContext(storage, StorageKey(bot_id=1, chat_id=1, user_id=1))
        await state.set_state(LoginFlow.password)
        await state.update_data(login_username="user", login_expires_at=0)
        message = SimpleNamespace(text="secret", delete=AsyncMock(), answer=AsyncMock())
        client = SimpleNamespace(authenticate=AsyncMock())
        await login_password(message, state, client)
        client.authenticate.assert_not_awaited()
        assert await state.get_data() == {}
        await storage.close()
    asyncio.run(run())


def test_chat_credentials_survive_restart_encrypted_and_failed_login_does_not_replace_them(tmp_path):
    async def run():
        config = replace(settings(), webetu_username=None, webetu_password=None,
                         credentials_path=tmp_path / "login.enc", credentials_key_path=tmp_path / "key")
        def handler(request):
            if request.url.path == "/api/authentication/v1/":
                import json
                credentials = json.loads(request.content)
                if credentials["password"] != "good-password":
                    return httpx.Response(401, json={"error": "invalid"})
                return httpx.Response(200, json={"uuid": "student", "token": "webetu-token"})
            if request.url.path == "/api/loginpwebetu":
                return httpx.Response(200, json={"token": "onou-token"})
            if request.url.path == "/api/getdepotres":
                return httpx.Response(200, json={"depots": []})
            return httpx.Response(404)
        one = WebEtuClient(config, transport=httpx.MockTransport(handler))
        try:
            await one.authenticate("student", "good-password", remember=True)
            original = config.credentials_path.read_bytes()
            with pytest.raises(WebEtuError):
                await one.authenticate("student", "bad-password", remember=True)
            assert config.credentials_path.read_bytes() == original
        finally:
            await one.close()
        two = WebEtuClient(config, transport=httpx.MockTransport(handler))
        try:
            await two.authenticate()
            assert two.authenticated
        finally:
            await two.close()
    asyncio.run(run())
