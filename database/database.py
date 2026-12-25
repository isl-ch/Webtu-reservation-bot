from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import aiosqlite


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    async def initialize(self) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS bot_users (
                    user_id INTEGER PRIMARY KEY,
                    password_version TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cycles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    confirmed_at TEXT,
                    completed_at TEXT,
                    dates_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    dry_run INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_id INTEGER NOT NULL REFERENCES cycles(id),
                    meal TEXT NOT NULL,
                    restaurant_id TEXT NOT NULL,
                    restaurant_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(cycle_id, meal)
                );
                """
            )
            columns = await (await db.execute("PRAGMA table_info(attempts)")).fetchall()
            if "plan_json" not in {row[1] for row in columns}:
                await db.execute("ALTER TABLE attempts ADD COLUMN plan_json TEXT")
            await db.commit()

    async def authorize_user(self, user_id: int, version: str) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute("INSERT INTO bot_users VALUES(?,?) ON CONFLICT(user_id) "
                             "DO UPDATE SET password_version=excluded.password_version", (user_id, version))
            await db.commit()

    async def authorized_users(self, version: str) -> list[int]:
        async with aiosqlite.connect(self.path) as db:
            rows = await (await db.execute("SELECT user_id FROM bot_users WHERE password_version=?", (version,))).fetchall()
            return [row[0] for row in rows]

    async def get_setting(self, key: str) -> str | None:
        async with aiosqlite.connect(self.path) as db:
            row = await (await db.execute("SELECT value FROM settings WHERE key=?", (key,))).fetchone()
            return row[0] if row else None

    async def set_setting(self, key: str, value: str) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            await db.commit()

    async def create_cycle(self, dates: list[str], dry_run: bool) -> int:
        now = datetime.now().astimezone().isoformat()
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(
                "INSERT INTO cycles(created_at,confirmed_at,dates_json,status,dry_run) VALUES(?,?,?,?,?)",
                (now, now, json.dumps(dates), "running", int(dry_run)),
            )
            await db.commit()
            return int(cur.lastrowid)

    async def record_attempt(
        self, cycle_id: int, meal: str, restaurant_id: str, restaurant_name: str,
        status: str, reason: str | None, plan: dict | None = None,
    ) -> None:
        now = datetime.now().astimezone().isoformat()
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """INSERT INTO attempts(cycle_id,meal,restaurant_id,restaurant_name,status,reason,created_at,updated_at,plan_json)
                VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(cycle_id,meal) DO UPDATE SET
                restaurant_id=excluded.restaurant_id, restaurant_name=excluded.restaurant_name,
                status=excluded.status, reason=excluded.reason, updated_at=excluded.updated_at,
                plan_json=COALESCE(excluded.plan_json,attempts.plan_json)""",
                (cycle_id, meal, restaurant_id, restaurant_name, status, reason, now, now,
                 json.dumps(plan, ensure_ascii=False) if plan is not None else None),
            )
            await db.commit()

    async def finish_cycle(self, cycle_id: int, status: str) -> None:
        now = datetime.now().astimezone().isoformat()
        async with aiosqlite.connect(self.path) as db:
            if status == "success":
                meals = await (await db.execute(
                    "SELECT meal FROM attempts WHERE cycle_id=? AND status='success'", (cycle_id,)
                )).fetchall()
                if {row[0] for row in meals} != {"breakfast", "lunch", "dinner"}:
                    status = "partial"
            await db.execute(
                "UPDATE cycles SET status=?, completed_at=? WHERE id=?", (status, now, cycle_id)
            )
            await db.commit()

    async def reminder_coverage(self) -> str | None:
        """Last covered calendar date, from fully verified live cycles only."""
        async with aiosqlite.connect(self.path) as db:
            rows = await (await db.execute(
                """SELECT dates_json FROM cycles c WHERE c.dry_run=0 AND c.status='success'
                AND (SELECT COUNT(DISTINCT a.meal) FROM attempts a
                     WHERE a.cycle_id=c.id AND a.status='success'
                     AND a.meal IN ('breakfast','lunch','dinner'))=3"""
            )).fetchall()
        from datetime import date
        dates = [date.fromisoformat(item) for row in rows for item in json.loads(row[0])]
        return max(dates).isoformat() if dates else None

    async def claim_reminder(self, coverage: str, local_date: str) -> bool:
        # Claim before Telegram I/O. A restart must not send the same day's
        # reminder twice. A known send failure releases the claim for retry.
        key = "reminder_delivery:" + coverage + ":" + local_date
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "INSERT OR IGNORE INTO settings(key,value) VALUES(?, 'sending')", (key,)
            )
            await db.commit()
            return cursor.rowcount == 1

    async def release_reminder(self, coverage: str, local_date: str) -> None:
        key = "reminder_delivery:" + coverage + ":" + local_date
        async with aiosqlite.connect(self.path) as db:
            await db.execute("DELETE FROM settings WHERE key=? AND value='sending'", (key,))
            await db.commit()

    async def complete_reminder(self, coverage: str, local_date: str, sent_at: str) -> None:
        key = "reminder_delivery:" + coverage + ":" + local_date
        async with aiosqlite.connect(self.path) as db:
            await db.execute("UPDATE settings SET value='sent' WHERE key=?", (key,))
            await db.execute(
                "INSERT INTO settings(key,value) VALUES('last_reminder_at',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (sent_at,)
            )
            await db.commit()

    async def recent_history(self, limit: int = 10) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute(
                """SELECT c.id,c.created_at,c.dates_json,c.status,c.dry_run,
                a.meal,a.restaurant_name,a.status attempt_status,a.reason
                FROM cycles c LEFT JOIN attempts a ON a.cycle_id=c.id
                WHERE c.id IN (SELECT id FROM cycles ORDER BY id DESC LIMIT ?)
                ORDER BY c.id DESC,a.id""", (limit,)
            )).fetchall()
            return [dict(row) for row in rows]

    async def retry_context(self, cycle_id: int, meal: str) -> dict[str, Any] | None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                """SELECT c.dates_json,c.dry_run,a.restaurant_id,a.restaurant_name,a.status,a.plan_json
                FROM cycles c JOIN attempts a ON a.cycle_id=c.id
                WHERE c.id=? AND a.meal=?""", (cycle_id, meal)
            )).fetchone()
            return dict(row) if row else None

    async def failed_meals(self, cycle_id: int) -> list[str]:
        async with aiosqlite.connect(self.path) as db:
            rows = await (await db.execute(
                "SELECT meal FROM attempts WHERE cycle_id=? AND status!='success' ORDER BY id", (cycle_id,)
            )).fetchall()
            return [row[0] for row in rows]

