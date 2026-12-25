import asyncio
import json
from datetime import date
from email.utils import formatdate

import httpx
import pytest

from tests.test_client import settings
from webetu.client import WebEtuClient, WebEtuError
from webetu.models import Meal
from webetu.models import Restaurant
from webetu.restaurants import RestaurantCatalog


def test_live_catalog_preserves_details_and_filters_each_meal() -> None:
    row = {"id": 183, "nameAR": "مطعم", "nameFR": "Restaurant",
           "nameEN": "Canteen", "isRu": 1, "breakfast": True,
           "lunch": False, "dinner": True}
    catalog = RestaurantCatalog.from_response("student-one", {"depots": [row]})
    assert catalog.by_id["183"].details == row
    assert catalog.by_id["183"].aliases == ("مطعم", "Restaurant", "Canteen")
    assert len(catalog.for_meal(Meal.BREAKFAST)) == 1
    assert catalog.for_meal(Meal.LUNCH) == []
    assert len(catalog.for_meal(Meal.DINNER)) == 1


def test_sign_in_populates_account_catalog_and_relogin_replaces_it() -> None:
    async def run() -> None:
        account = "student-one"
        requested_accounts = []
        rejected = False

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/authentication/v1/":
                if rejected:
                    return httpx.Response(401, json={"error": "invalid"})
                return httpx.Response(200, json={"token": "webetu-token", "uuid": account})
            if request.url.path == "/api/loginpwebetu":
                assert json.loads(request.content)["uuid"] == account
                return httpx.Response(200, json={"token": "onou-token"})
            if request.url.path == "/api/getdepotres":
                requested_accounts.append(request.url.params["uuid"])
                row = {"id": 1 if account == "student-one" else 2,
                       "nameAR": account + " restaurant", "breakfast": True,
                       "lunch": False, "dinner": True}
                return httpx.Response(200, json={"depots": [row]})
            return httpx.Response(404)

        client = WebEtuClient(settings(), transport=httpx.MockTransport(handler))
        try:
            await client.authenticate()
            assert client.restaurant_catalog.student_id == "student-one"
            assert list(client.restaurant_catalog.by_id) == ["1"]
            await client.restaurants()
            assert requested_accounts == ["student-one"]
            account = "student-two"
            await client.authenticate()
            assert client.restaurant_catalog.student_id == "student-two"
            assert list(client.restaurant_catalog.by_id) == ["2"]
            assert requested_accounts == ["student-one", "student-two"]
            rejected = True
            with pytest.raises(WebEtuError):
                await client.authenticate()
            assert not client.authenticated
            assert client.restaurant_catalog is None
        finally:
            await client.close()

    asyncio.run(run())


def test_history_matches_live_names_and_does_not_confuse_breakfast_with_lunch() -> None:
    dates = [date(2026, 12, day) for day in (4, 5, 6)]
    rows = [{"date_reserve": day.isoformat(), "mealtype_fr": "Petit-déjeuner",
             "depot_fr": "Restaurant A"} for day in dates]
    restaurant = Restaurant("183", "مطعم", aliases=("Restaurant A",))
    assert WebEtuClient._history_matches(rows, 1, restaurant, dates)
    assert not WebEtuClient._history_matches(rows, 2, restaurant, dates)
    assert not WebEtuClient._history_matches(rows[:2], 1, restaurant, dates)


def test_signing_clock_uses_fresh_https_server_date() -> None:
    async def run() -> None:
        server_time = 1796325533

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/authentication/v1/":
                return httpx.Response(200, headers={"Date": formatdate(server_time, usegmt=True)},
                                     json={"token": "webetu-token", "uuid": "student-one"})
            assert abs(int(request.headers["X-Timestamp"]) - server_time) < 3
            if request.url.path == "/api/loginpwebetu":
                return httpx.Response(200, json={"token": "onou-token"})
            if request.url.path == "/api/getdepotres":
                return httpx.Response(200, json={"depots": []})
            return httpx.Response(404)

        client = WebEtuClient(settings(), transport=httpx.MockTransport(handler))
        try:
            await client.authenticate()
            assert client.authenticated
        finally:
            await client.close()

    asyncio.run(run())
