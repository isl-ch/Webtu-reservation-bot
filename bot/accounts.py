"""Separate API sessions, encrypted logins and SQLite files for each student."""

from dataclasses import replace
import asyncio

from bot.access import password_version
from database.database import Database
from webetu.client import WebEtuClient


class Accounts:
    def __init__(self, settings, db, client):
        self.settings, self.registry = settings, db
        self.clients = {settings.authorized_user_id: client}
        self.databases = {settings.authorized_user_id: db}
        self._creation_lock = asyncio.Lock()

    async def user_ids(self):
        users = {self.settings.authorized_user_id}
        if self.settings.access_password_hash:
            users.update(await self.registry.authorized_users(password_version(self.settings.access_password_hash)))
        return sorted(users)

    async def context(self, user_id):
        async with self._creation_lock:
            return await self._context(user_id)

    async def _context(self, user_id):
        if user_id not in self.databases:
            folder = self.settings.database_path.parent / ".secrets" / "users" / str(int(user_id))
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            config = replace(self.settings, authorized_user_id=user_id,
                             database_path=folder / "history.sqlite3", webetu_username=None, webetu_password=None,
                             webetu_wilaya=None, webetu_residence=None,
                             credentials_path=folder / "webetu.enc", credentials_key_path=folder / "webetu.key")
            db = Database(config.database_path)
            await db.initialize()
            self.databases[user_id] = db
            self.clients[user_id] = WebEtuClient(config)
        return self.clients[user_id], self.databases[user_id]

    async def close(self):
        for client in self.clients.values():
            await client.close()
