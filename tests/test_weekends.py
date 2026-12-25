import asyncio
import json
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from bot.handlers import begin, pick, confirm, retry_failed
from bot.planning import day_group, selection_steps
from bot.states import ReservationFlow
from database.database import Database
from tests.test_client import settings
from tests.test_scheduler import with_worker_wakeups
from webetu import Meal, Restaurant, WebEtuClient
from webetu.models import ReservationResult


DATES = [date(2026, 12, day) for day in (24, 25, 26)]  # Thursday, Friday, Saturday.
CENTRAL, RESIDENCE = Restaurant("1", "Central"), Restaurant("2", "Residence")


@pytest.mark.parametrize("start,count", [(date(2026, 12, 20), 3), (DATES[0], 6), (DATES[1], 6)])
def test_only_relevant_groups_are_requested(start, count):
    dates = [(start + timedelta(days=i)).isoformat() for i in range(3)]
    assert len(selection_steps(dates)) == count
    assert day_group(date(2026, 12, 25)) == "weekend"
    assert day_group(date(2026, 12, 26)) == "weekend"
    assert day_group(date(2026, 12, 27)) == "weekday"


def test_mixed_flow_confirmation_persistence_and_failed_meal_retry(tmp_path):
    async def run():
        storage = MemoryStorage()
        state = FSMContext(storage, StorageKey(bot_id=1, chat_id=1, user_id=1))
        db = Database(tmp_path / "test.sqlite3")
        await db.initialize()
        config = replace(settings(), dry_run=False)
        async def submit(meal, plan):
            return ReservationResult(meal, meal != Meal.LUNCH, meal != Meal.LUNCH, "test result")
        client = SimpleNamespace(settings=config, restaurants=AsyncMock(return_value=[CENTRAL, RESIDENCE]),
                                 eligible_dates=AsyncMock(return_value=DATES), reserve_plan=AsyncMock(side_effect=submit))
        message = SimpleNamespace(answer=AsyncMock(), edit_text=AsyncMock())
        await begin(message, state, client)
        assert "Weekday" in message.answer.call_args.args[0]
        # Wrong-group and old-format buttons cannot advance the flow.
        for payload in ("pick:breakfast:weekend:1", "pick:breakfast:0", "pick:breakfast:weekday:-1"):
            await pick(SimpleNamespace(data=payload, answer=AsyncMock(), message=message), state)
            assert (await state.get_data())["step"] == 0
        for meal in Meal:
            for group, index in (("weekday", 0), ("weekend", 1)):
                callback = SimpleNamespace(data=f"pick:{meal.value}:{group}:{index}", answer=AsyncMock(), message=message)
                await pick(callback, state)
        assert await state.get_state() == ReservationFlow.confirm.state
        preview = message.edit_text.call_args.args[0]
        assert "Thu 2026-12-24: Central" in preview
        assert "Fri 2026-12-25: Residence" in preview
        client.reserve_plan.assert_not_awaited()
        await confirm(SimpleNamespace(answer=AsyncMock(), message=message), state, client, db)
        assert client.reserve_plan.await_count == 3
        for call in client.reserve_plan.call_args_list:
            assert call.args[1] == {DATES[0]: CENTRAL, DATES[1]: RESIDENCE, DATES[2]: RESIDENCE}
        assert await db.reminder_coverage() is None
        row = await db.retry_context(1, "lunch")
        assert json.loads(row["plan_json"])["2026-12-25"]["id"] == "2"
        client.reserve_plan.side_effect = None
        client.reserve_plan.return_value = ReservationResult(Meal.LUNCH, True, True, "Verified")
        await retry_failed(SimpleNamespace(data="retry:1:lunch", answer=AsyncMock(), message=message), client, db)
        assert client.reserve_plan.call_args.args == (Meal.LUNCH, {DATES[0]: CENTRAL, DATES[1]: RESIDENCE, DATES[2]: RESIDENCE})
        assert await db.reminder_coverage() == "2026-12-26"
        await retry_failed(SimpleNamespace(data="retry:1:breakfast", answer=AsyncMock(), message=message), client, db)
        assert client.reserve_plan.await_count == 4  # successful meal not repeated.
        await db.initialize()  # Migration is repeatable, persisted mapping unchanged.
        assert json.loads((await db.retry_context(1, "lunch"))["plan_json"]) == json.loads(row["plan_json"])
        await storage.close()
    asyncio.run(with_worker_wakeups(run()))


@pytest.mark.parametrize("scenario", ["success", "wrong-history", "partial-history", "unavailable", "timeout", "dry-run"])
def test_mixed_restaurants_keep_three_requests_verify_each_date_and_prevent_duplicates(scenario):
    async def run():
        submitted = []
        def handler(request):
            path = request.url.path
            if path == "/api/authentication/v1/":
                return httpx.Response(200, json={"token": "test", "uuid": "student"})
            if path == "/api/loginpwebetu":
                return httpx.Response(200, json={"token": "test"})
            if path == "/api/getdepotres":
                return httpx.Response(200, json={"depots": [
                    {"id": 1, "nameEN": "Central"},
                    {"id": 2, "nameEN": "Residence", "breakfast": True, "dinner": True,
                     "lunch": scenario != "unavailable"}]})
            if path == "/api/reservemeal":
                submitted.append(json.loads(request.content))
                if scenario == "timeout":
                    raise httpx.ReadTimeout("mock timeout", request=request)
                return httpx.Response(200, json={"status": "success"})
            if path == "/api/meal-reservations/student":
                rows = [json.loads(item) for body in submitted for item in body["details"]]
                if scenario == "wrong-history":
                    rows = [dict(row, idDepot=1) for row in rows]
                elif scenario == "partial-history":
                    rows = rows[:-1]
                return httpx.Response(200, json={"data": rows})
            return httpx.Response(404)
        config = replace(settings(), dry_run=scenario == "dry-run")
        client = WebEtuClient(config, transport=httpx.MockTransport(handler))
        client.eligible_dates = AsyncMock(return_value=DATES)
        plan = {DATES[0]: CENTRAL, DATES[1]: RESIDENCE, DATES[2]: RESIDENCE}
        try:
            results = [await client.reserve_plan(meal, plan) for meal in Meal]
            for meal, result in zip(Meal, results):
                assert result.verified == (scenario in {"success", "timeout", "dry-run"} or
                                           (scenario == "unavailable" and meal != Meal.LUNCH))
            expected = 0 if scenario == "dry-run" else 2 if scenario == "unavailable" else 3
            assert len(submitted) == expected
            for body in submitted:
                details = [json.loads(item) for item in body["details"]]
                assert [item["idDepot"] for item in details] == [1, 2, 2]
                assert [item["date_reserve"] for item in details] == [day.isoformat() for day in DATES]
                assert len({item["menu_type"] for item in details}) == 1
            if scenario != "dry-run":
                await client.reserve_plan(Meal.BREAKFAST, plan)
                assert len(submitted) == expected  # no duplicate after success or uncertain/partial outcome.
        finally:
            await client.close()
    asyncio.run(run())
